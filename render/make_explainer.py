"""Ролик Vice Explained (GTA 6 how-to с озвучкой): python -X utf8 make_explainer.py <explainer.json>

explainer.json (пути - относительно папки файла):
{
  "hook": "Never steal a *Tesla* in GTA 6",        # текст сверху первые ~2,5 с (*слово* - бирюзой)
  "script": "Never steal a Tesla in GTA 6. ...",    # текст диктора (45-70 слов, первое слово - сразу)
  "voice": {"engine": "kokoro" | "edge" | "elevenlabs" | "omnivoice", "id": "am_puck", "bass": 7,
            "max_pause": 0.08},                     # бас дБ, самая длинная пауза с; скорость - всегда родная
  "layout": "full" | "blur",                        # игра на весь экран (кроп 9:16) | 16:9 на размытом фоне
  "shots": [                                        # по порядку; длина шота - до слова "until" в голосе
    {"map": "@/assets/map/kelly.png", "from": [960, 600, 1000], "to": [780, 700, 420],   # или end-start
     "pin": [780, 696], "label": "KELLY COUNTY", "until": "Starlet"},  # карта: окно 9:16 (центр x,y, высота)
    {"src": "src/a.mp4", "start": 1, "end": 9, "x": 960,
     "box": [0, 0, 1920, 1080], "until": "help", "whoosh": true}],
  "game_under": 42,                                 # игра на столько LU тише голоса (как k01; не трогать без Тиграна)
  "cover": {"text": "NEVER *STEAL* THIS", "t": 3.0},  # обложка: текст до 3 слов и секунда ролика
  "out": "clip.mp4"
}
Шоты идут по порядку и режутся под длину голоса (+0,4 с хвост); не хватает - последний шот повторяется.
"@/..." - путь от папки pipeline. Whoosh - на стыках с "whoosh": true и после карты.
Слова с таймингами - Groq Whisper по готовому голосу, написание - из сценария (align_script).
Ключи: ELEVENLABS_API_KEY, GROQ_API_KEY (переменные среды). Модель Kokoro - %LOCALAPPDATA%/claude-tools/kokoro
(или KOKORO_DIR). Результат рядом с explainer.json: clip.mp4, cover.jpg, story.jpg, voice.wav, words.json.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import map_fx

HERE = Path(__file__).resolve().parent
FONT_FILE = HERE / "fonts" / "LuckiestGuy-Regular.ttf"
# интро канала (Тигран 2026-11-25): синяя волна-портал поверх начала ролика (чёрный фон вырезан, intro_portal.mov),
# ускорено: волна x2, лучи с обычной скоростью (intro_fast_A.mov, 0,77 с; "intro" в explainer.json - другой файл)
# Звук (Тигран 2026-12-17): только интро - «Deep Whoosh #1» (Kinoton, CC0; «интро-звук из той версии нравится»);
# на склейках и метке карты звуков нет («эффекты не подходят к нашим роликам»). Кредиты - assets/sfx_credits.txt.
FLASH, PORTAL_SFX = HERE / "assets" / "intro_fast_A.mov", HERE / "assets" / "portal_modern.wav"
# Музыка (Тигран 2026-12-17): музыка из рилса instagram.com/reel/Dgge--bNoW1 (gola.launcher), «вжухи» автора убраны,
# 18,5 с как в рилсе. Трек не опознан, лицензия неизвестна (риск претензии Content ID) - решение Тиграна.
MUSIC = HERE / "assets" / "music_bed.mp3"
MUSIC_GAP = 20            # музыка на 20 LU тише голоса: слышна, но не мешает
VOICE_LUFS = -16          # голос в миксе до финальной громкости
GAME_UNDER = 42           # игра под голосом на 42 LU тише - эталон k01 (Тигран 2026-11-26: звук как в первом ролике)
CTA = r"*Subscribe*\Nfor daily GTA 6 guides"  # текст сверху последние 1,6 с; "cta": false в explainer.json - без него (A/B)
W, H, FPS = 1080, 1920, 30
TEAL, ORANGE, NIGHT = "00C4FC", "FF8A3D", "0B1026"   # акцент - голубой из интро (#00C4FC), основной синий интро - BLUE
BLUE, NAVY = "0050FB", "06164A"                       # обводка субтитров - тёмно-синяя (в тон интро)
SAFE_X0, SAFE_X1 = 110, 970                     # телефоны срезают края
SUB_Y = {"full": 1380, "blur": 1530}
HOOK_TOP, HOOK_LINE = 260, 128                  # хук и призыв сверху: верх строки и шаг строк (хук до 2 строк, призыв - 3)
# Водяной знак (Тигран 2026-12-05: «как в семейном канале», только новые ролики - вышедшие не трогаем): ник канала,
# белый 70 %, мягкая тень, заглавные 26 px (ASS 35), по центру под местом хука и призыва (3 строки) с зазором 1,2 %
# высоты - ниже кнопок верха телефона (13 %), выше колонки справа (55 %), не задевает хук, призыв и субтитры.
WM_TEXT, WM_FS, WM_OPACITY = "@VICEFINDER", 35, 0.70
WM_Y = HOOK_TOP + 3 * HOOK_LINE + round(H * 0.012)   # призыв «Subscribe for daily GTA 6 guides» - 3 строки
# Карта на экране не меньше MAP_MIN: зум к месту, метка села, подпись встала (map_fx.T_DONE 1,4 с) + чуть посмотреть - и
# сразу дальше. Голос не ждёт карту (Тигран 2026-12-17: «голос не останавливался, шёл по драйву; после карты никакой
# задержки»): фраза с местом короче - речь идёт дальше поверх карты, пауз нет. С 2026-12-17 на карте только метка,
# без линии маршрута (было 2,5 с под маршрут; до того 3,6 с и тишина в голосе - map_holds).
MAP_MIN = 2.0


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def ffprobe_dur(p: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(p)], capture_output=True, text=True).stdout)


# ---------- голос ----------
# Голос делается одинаково для любого движка: сырой TTS -> паузы сжаты до max_pause (речь без остановок,
# как у референса: у «Последней извилины» пауза между фразами <= 0,16 с) -> бас -> тайминги слов (Groq Whisper,
# написание - из сценария). Скорость речи - родная, без ускорения и замедления (Тигран 2026-12-17: «не ускоряй, не
# замедляй голос»; до этого подгонка под wps 5,0 - Kokoro am_puck сам читает ~3,5 слова/с). "wps"/"speed" не читаются.
def tts_kokoro(text: str, v: dict, raw: Path):
    from kokoro_onnx import Kokoro
    import soundfile as sf
    d = Path(os.environ.get("KOKORO_DIR") or Path(os.environ.get("LOCALAPPDATA", "")) / "claude-tools" / "kokoro")
    k = Kokoro(str(d / "kokoro-v1.0.onnx"), str(d / "voices-v1.0.bin"))
    audio, sr = k.create(text, voice=v["id"], speed=1.0,
                         lang="en-gb" if v["id"].startswith("b") else "en-us")   # bm_/bf_ - британские
    sf.write(raw, audio, sr)


def tts_edge(text: str, v: dict, raw: Path):
    """Голоса Microsoft (Edge, бесплатно, нужен интернет): en-US-ChristopherNeural, en-US-GuyNeural ..."""
    import asyncio
    import edge_tts
    mp3 = raw.with_suffix(".mp3")
    asyncio.run(edge_tts.Communicate(text, v["id"]).save(str(mp3)))
    run("ffmpeg", "-v", "error", "-y", "-i", mp3, raw)


def tts_elevenlabs(text: str, v: dict, raw: Path):
    body = json.dumps({"text": text, "model_id": v.get("model", "eleven_multilingual_v2"),
                       "voice_settings": {"stability": v.get("stability", 0.4), "similarity_boost": 0.75,
                                          "style": v.get("style", 0.35), "use_speaker_boost": True}}).encode()
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{v['id']}?output_format=mp3_44100_128",
                                 data=body, headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"],
                                                     "Content-Type": "application/json", "User-Agent": "vice-explained"})
    mp3 = raw.with_suffix(".mp3")
    with urllib.request.urlopen(req, timeout=300) as r:
        mp3.write_bytes(r.read())
    run("ffmpeg", "-v", "error", "-y", "-i", mp3, raw)


OMNI = "https://k2-fsa-omnivoice.hf.space/gradio_api"


def tts_omnivoice(text: str, v: dict, raw: Path):
    """OmniVoice, дизайн голоса по описанию (пресеты VoiceStudio: "The Ogre" = male, middle-aged, very low pitch).
    Бесплатно через демо на HuggingFace. v["id"] - "gender, age, pitch[, accent]" по-английски."""
    def get(url, data=None):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                                              "User-Agent": "vice-explained"})
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.read().decode()
    params = json.loads(get(f"{OMNI}/info"))["named_endpoints"]["/_design_fn"]["parameters"]
    want = [w.strip().lower() for w in v["id"].split(",")]
    attrs = []                                   # gender, age, pitch, style, accent, dialect: "Auto" или пункт списка
    for p in params[9:]:
        hit = [e for e in p["type"]["enum"] if e.split(" / ")[0].lower() in want]
        attrs.append(hit[0] if hit else "Auto")
    data = [text, "English", v.get("steps", 32), 2.0, True, 1.0, None, True, True] + attrs
    ev = json.loads(get(f"{OMNI}/call/_design_fn", json.dumps({"data": data}).encode()))["event_id"]
    out = get(f"{OMNI}/call/_design_fn/{ev}")
    if "event: complete" not in out:
        raise RuntimeError(f"OmniVoice: {out[-400:]}")
    audio = json.loads(out.split("event: complete")[1].split("data:", 1)[1].strip().splitlines()[0])[0]
    tmp = raw.with_suffix(".omni" + Path(audio["path"]).suffix)
    tmp.write_bytes(urllib.request.urlopen(urllib.request.Request(audio["url"], headers={"User-Agent": "vice-explained"}),
                                           timeout=300).read())
    run("ffmpeg", "-v", "error", "-y", "-i", tmp, raw)
    tmp.unlink()


TTS = {"kokoro": tts_kokoro, "edge": tts_edge, "elevenlabs": tts_elevenlabs, "omnivoice": tts_omnivoice}


def tighten(src: Path, dst: Path, max_pause: float) -> float:
    """Паузы тише -42 дБ длиннее max_pause сжимаются до max_pause (середина вырезается, стык - 8 мс).
    Тишина в начале и в конце убирается. Возвращает длину речи, с."""
    import numpy as np
    import soundfile as sf
    x, sr = sf.read(src, dtype="float32")
    x = x.mean(1) if x.ndim > 1 else x
    hop = int(sr * 0.01)
    rms = np.sqrt(np.convolve(x ** 2, np.ones(hop) / hop, "same"))
    loud = 20 * np.log10(rms + 1e-9) > -42
    idx = np.flatnonzero(loud)
    x, loud = x[idx[0]:idx[-1] + 1], loud[idx[0]:idx[-1] + 1]
    keep, fade, i, n = [], int(sr * 0.008), 0, len(x)
    while i < n:
        j = i
        while j < n and loud[j] == loud[i]:
            j += 1
        seg = x[i:j]
        if not loud[i] and (j - i) > max_pause * sr:            # длинная пауза -> половинки по краям
            h = int(max_pause * sr / 2)
            a, b = seg[:h].copy(), seg[-h:].copy()
            ramp = np.linspace(1, 0, fade, dtype=np.float32)
            a[-fade:] *= ramp
            b[:fade] *= ramp[::-1]
            seg = np.concatenate([a, b])
        keep.append(seg)
        i = j
    y = np.concatenate(keep)
    sf.write(dst, y, sr)
    return len(y) / sr


SAY = {"WAiNK": "Wink", "Zorrusso": "Zorusso"}            # общие названия игры, которые TTS читает по буквам


def voice(cfg: dict, folder: Path) -> tuple[Path, list[dict]]:
    """voice: {"engine": "kokoro"|"edge"|"elevenlabs", "id": ..., "bass": 7 (дБ), "max_pause": 0.08 (с)},
    скорость родная. Готовый voice.wav + words.json (кэш по сценарию и настройкам)."""
    v, text = cfg["voice"], cfg["script"]
    say = {**SAY, **cfg.get("say", {})}                 # произношение: слово сценария -> как читать (субтитры - сценарий)
    spoken = " ".join(say.get(w.strip(".,!?"), w.strip(".,!?")) + w[len(w.rstrip(".,!?")):] for w in text.split())
    key = hashlib.sha1(json.dumps([text, v, say], sort_keys=True).encode()).hexdigest()[:12]
    wav, wj = folder / "voice.wav", folder / "words.json"
    if wav.exists() and wj.exists() and json.loads(wj.read_text(encoding="utf-8")).get("key") == key:
        return wav, json.loads(wj.read_text(encoding="utf-8"))["words"]
    raw, tight = folder / "voice_raw.wav", folder / "voice_tight.wav"
    TTS[v["engine"]](spoken, v, raw)
    tighten(raw, tight, v.get("max_pause", 0.08))
    af = [f"lowshelf=f=120:g={v.get('bass', 0)}", "highshelf=f=6000:g=-2"]
    run("ffmpeg", "-v", "error", "-y", "-i", tight, "-af", ",".join(af), "-ar", "48000", "-ac", "1", wav)
    words = monotonic(align_script(text.split(), groq_words(wav)))
    wj.write_text(json.dumps({"key": key, "tempo": 1.0, "words": words}, ensure_ascii=False, indent=1),
                  encoding="utf-8")
    for p in (raw, tight, raw.with_suffix(".mp3")):
        p.unlink(missing_ok=True)
    return wav, words


def monotonic(words: list[dict]) -> list[dict]:
    """Время слов только вперёд: начало не раньше начала предыдущего + 20 мс, конец не раньше начала."""
    t = -1.0
    for w in words:
        w["start"] = round(max(w["start"], t + 0.02), 3)
        w["end"] = round(max(w["end"], w["start"] + 0.04), 3)
        t = w["start"]
    return words


def groq_words(audio: Path) -> list[dict]:
    boundary = uuid.uuid4().hex
    fields = {"model": "whisper-large-v3-turbo", "response_format": "verbose_json",
              "timestamp_granularities[]": "word", "language": "en"}
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                    for k, v in fields.items())
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
             "Content-Type: audio/wav\r\n\r\n").encode() + audio.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request("https://api.groq.com/openai/v1/audio/transcriptions", data=body, headers={
        "Authorization": f"Bearer {os.environ.get('VF_GROQ_KEY') or os.environ['GROQ_API_KEY']}",
        "Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "vice-explained"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return [{"word": w["word"].strip(), "start": w["start"], "end": w["end"]} for w in json.load(r)["words"]]


def align_script(script: list[str], heard: list[dict]) -> list[dict]:
    """Слова сценария с таймингами Whisper: совпавшие - время услышанного слова, расхождения
    («Key Lento» -> «Kielento») - время услышанного куска делится между словами сценария по длине."""
    import difflib
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    out = []
    ops = difflib.SequenceMatcher(None, [norm(w) for w in script], [norm(h["word"]) for h in heard],
                                  autojunk=False).get_opcodes()
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            out += [{"word": script[i1 + k], "start": heard[j1 + k]["start"], "end": heard[j1 + k]["end"]}
                    for k in range(i2 - i1)]
        elif tag in ("replace", "delete"):
            if j2 > j1:
                a, b = heard[j1]["start"], heard[j2 - 1]["end"]
            else:                                            # Whisper слово не услышал - между соседями
                a = out[-1]["end"] if out else 0.0
                b = heard[j1]["start"] if j1 < len(heard) else a + 0.3 * (i2 - i1)
            chunk = script[i1:i2]
            total = sum(len(w) for w in chunk) or 1
            t = a
            for w in chunk:
                e = t + (b - a) * len(w) / total
                out.append({"word": w, "start": round(t, 3), "end": round(e, 3)})
                t = e
    return out



# ---------- картинка ----------
def asset(folder: Path, p: str) -> Path:
    return (HERE / p[2:]) if p.startswith("@/") else (folder / p).resolve()


def word_time(words: list[dict], phrase: str, after: float) -> float | None:
    """Начало фразы phrase (1-3 слова подряд) в голосе после секунды after - склейка шота точно под слово."""
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    keys = [norm(k) for k in phrase.split()]
    for i, w in enumerate(words):
        if w["start"] > after + 0.05 and [norm(x["word"]) for x in words[i:i + len(keys)]] == keys:
            return w["start"]
    return None


def render_map(s: dict, folder: Path, length: float, out: Path) -> list[list[float]]:
    """Карта игры: плавный наезд окна 9:16 от "from" к "to" (центр x, y и высота окна в пикселях кадра),
    бирюзовые расходящиеся кольца на "pin" и подпись "label". Возвращает рамки метки и подписи по кадрам
    [t, x0, y0, x1, y1] - для проверки, что они не наезжают на хук и субтитры."""
    src = Image.open(asset(folder, s["map"])).convert("RGB")
    bg = max(src.resize((64, 36)).getcolors(64 * 36))[1]      # цвет фона карты (самый частый) - поля вокруг,
    pad = 700                                                # чтобы метку у края кадра можно было поставить в центр
    im = Image.new("RGB", (src.width + 2 * pad, src.height + 2 * pad), bg)
    d0 = ImageDraw.Draw(src)                                 # убрать чужое: вебку стримера, меню, деньги, подсказки
    for r in s.get("mask", [[0, 0, 1920, 118], [0, 0, 540, 315], [1640, 780, 1920, 1080], [1740, 110, 1920, 180], [620, 985, 1300, 1050]]):
        d0.rectangle(r, fill=bg)
    im.paste(src, (pad, pad))
    s = dict(s, **{k: [v[0] + pad, v[1] + pad, *v[2:]] for k, v in s.items() if k in ("from", "to", "pin")})
    iw, ih = im.size
    n = max(1, round(length * FPS))
    (x0, y0, h0), (x1, y1, h1) = s["from"], s["to"]
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-f", "lavfi", "-t", f"{length:.3f}", "-i",
                             "anullsrc=r=48000:cl=stereo", "-shortest", "-c:v", "libx264", "-preset", "fast",
                             "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
                             str(out)], stdin=subprocess.PIPE)
    f_label = font(78)
    boxes = []
    for k in range(n):
        p = min(1.0, k / max(1, n * 0.8 - 1))
        e = p * p * (3 - 2 * p)                                      # плавно (smoothstep), в конце - держим
        h = h0 + (h1 - h0) * e
        w = h * W / H
        cx, cy = x0 + (x1 - x0) * e, y0 + (y1 - y0) * e
        left = max(0.0, min(iw - w, cx - w / 2))
        top = max(0.0, min(ih - h, cy - h / 2))
        fr = im.transform((W, H), Image.Transform.EXTENT, (left, top, left + w, top + h),
                          Image.Resampling.BICUBIC)
        if "pin" in s:
            px, py = (s["pin"][0] - left) * W / w, (s["pin"][1] - top) * H / h
            t = k / FPS
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            for j in range(2):                                       # два расходящихся кольца
                ph = (t * 1.2 + j * 0.5) % 1.0
                r = 40 + 120 * ph
                od.ellipse((px - r, py - r, px + r, py + r), outline=(25, 227, 209, int(255 * (1 - ph))), width=10)
            fr.paste(ov, (0, 0), ov)
            d = ImageDraw.Draw(fr)
            d.ellipse((px - 26, py - 26, px + 26, py + 26), fill="#" + TEAL, outline="black", width=6)
            box = [px - 160, py - 160, px + 160, py + 160]
            if s.get("label") and e > 0.35:
                lab = s["label"].upper()
                tw = d.textlength(lab, font=f_label)
                lx = max(SAFE_X0 + 28, min(SAFE_X1 - 28 - tw, px - tw / 2))
                ly = py + 90 if py < H * 0.62 else py - 190
                d.rounded_rectangle((lx - 28, ly - 14, lx + tw + 28, ly + 96), 26, fill="#" + NIGHT,
                                    outline="#" + TEAL, width=6)
                d.text((lx, ly), lab, font=f_label, fill="white")
                box = [min(box[0], lx - 28), min(box[1], ly - 14), max(box[2], lx + tw + 28), max(box[3], ly + 96)]
            boxes.append([round(t, 2), *[round(b) for b in box]])
        proc.stdin.write(fr.tobytes())
    proc.stdin.close()
    if proc.wait():
        raise SystemExit("render_map: ffmpeg")
    return boxes


def sentence_end(words: list[dict], t: float, limit: float = 3.0) -> float:
    """Карта не уходит посреди фразы с названием места (2026-12-06: в вышедших роликах карта обрывалась на «Lento»,
    «Capri», «Vice City»): секунда t -> начало следующего предложения, если оно не дальше limit с."""
    k = next((n for n, w in enumerate(words) if w["start"] >= t - 0.01), None)
    if k is None or k == 0 or words[k - 1]["word"][-1:] in ".!?":
        return t
    for n in range(k, len(words) - 1):
        if words[n]["end"] > t + limit:
            break
        if words[n]["word"][-1:] in ".!?":
            return words[n + 1]["start"]
    return t


def plan(cfg: dict, words: list[dict], dur: float) -> list[tuple]:
    """Шоты под голос: (шот, от, до, длина по словам). Карта - до конца фразы с местом и не короче MAP_MIN (голос
    не ждёт: идёт дальше поверх карты); шот, чья склейка оказалась внутри карты, пропускается."""
    parts, have, i = [], 0.0, 0
    shots = cfg["shots"]
    while have < dur - 0.02:
        s = shots[min(i, len(shots) - 1)]
        want = s["end"] - s["start"] if "src" in s else s.get("len", 2.5)
        if s.get("until") and i < len(shots):
            t = word_time(words, s["until"], have)
            if t is None and parts and "map" in parts[-1][0] and word_time(words, s["until"], -1) is not None:
                i += 1                                    # его слова уже прозвучали под картой
                continue
            if t is not None:
                want = (sentence_end(words, t) if "map" in s else t) - have
        natural = max(0.3, min(want, dur - have))
        length = max(natural, MAP_MIN) if "map" in s else natural
        parts.append((s, s.get("start", 0), s.get("start", 0) + length, natural))
        have += length
        i += 1
    return parts


def build_video(cfg: dict, folder: Path, dur: float, words: list[dict]) -> Path:
    """Шоты подряд под длину голоса -> 1080x1920; звук игры - дорожкой шотов."""
    parts = [p[:3] for p in plan(cfg, words, dur)]
    segs, overlays = [], []
    starts = [sum(b - a for _, a, b in parts[:k]) for k in range(len(parts))]
    for n, (s, a, b) in enumerate(parts):
        out = folder / f"seg{n}.mp4"
        if "map" in s and ("style" in s or s["map"].endswith("leonida.jpg")):  # карта Rockstar + анимация (map_fx.py)
            boxes, pops = map_fx.render(s, asset(folder, s["map"]), b - a, out, W, H, FPS, FONT_FILE, TEAL, NIGHT,
                                        (SAFE_X0, SAFE_X1))
            overlays += [[starts[n] + t, *box] for t, *box in boxes]
            cfg.setdefault("_pops", []).extend(starts[n] + x for x in pops)
            segs.append(out)
            continue
        if "map" in s:
            overlays += [[starts[n] + t, *box] for t, *box in render_map(s, folder, b - a, out)]
            segs.append(out)
            continue
        src = asset(folder, s["src"])
        # "box": [x, y, w, h] - где в кадре исходника сама игра (без вебки и чёрных полос бывшего Reels)
        bx, by, bw, bh = s.get("box", [0, 0, 1920, 1080])
        pre = f"crop={bw}:{bh}:{bx}:{by}," if "box" in s else ""
        if s.get("layout", cfg.get("layout", "full")) == "full":   # кроп 9:16 по высоте игры, центр - x
            ch = bh - s.get("cut_bottom", cfg.get("cut_bottom", 150))  # низ кадра - субтитры и подсказки игры:
            cw = min(bw, round(ch * 9 / 16 / 2) * 2)                  # срезаем, чтобы не было двух субтитров
            cx = max(0, min(bw - cw, s.get("x", bx + bw / 2) - bx - cw / 2))
            vf = f"{pre}crop={cw}:{ch}:{cx:.0f}:0,scale={W}:{H}:flags=lanczos,setsar=1,fps={FPS}"
        else:                                       # игра целиком по центру, вокруг - та же игра размыто и темнее
            vf = (f"{pre}split[a][b];[a]scale=-2:{H},crop={W}:{H},boxblur=28:2,eq=brightness=-0.18[bg];"
                  f"[b]scale={W - 80}:-2:flags=lanczos[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2-110,setsar=1,fps={FPS}")
        run("ffmpeg", "-v", "error", "-y", "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", src, "-vf", vf,
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-c:a", "aac", "-ar", "48000", "-ac", "2", out)
        segs.append(out)
    lst = folder / "segs.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in segs), encoding="utf-8")
    joined = folder / "joined.mp4"
    run("ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined)
    cfg["_cuts"] = [starts[k] for k in range(1, len(parts))
                    if parts[k][0].get("whoosh") or "map" in parts[k - 1][0]]
    (folder / "timeline.json").write_text(json.dumps({                 # для check_explainer.py
        "shots": [{"kind": "map" if "map" in s else "src", "src": s.get("src") or s.get("map"), "from": round(a, 2),
                   "to": round(b, 2), "at": round(starts[k], 2), "len": round(b - a, 2)}
                  for k, (s, a, b) in enumerate(parts)],
        "overlays": overlays, "whoosh": [round(c, 2) for c in cfg["_cuts"]]}, indent=1), encoding="utf-8")
    return joined


# ---------- текст ----------
def wm_box() -> list[int]:
    """Рамка водяного знака [x0, y0, x1, y1] в пикселях кадра."""
    w = font(WM_FS).getlength(WM_TEXT)
    return [round(W / 2 - w / 2), WM_Y, round(W / 2 + w / 2), WM_Y + WM_FS]


def wm_tags() -> str:
    """ASS: по центру сверху на WM_Y; прозрачная обводка нужна, чтобы blur размыл только тень, не буквы."""
    a = lambda o: f"&H{round(255 * (1 - o)):02X}&"
    return (rf"\an8\pos({W // 2},{WM_Y})\1a{a(WM_OPACITY)}\bord2\3a&HFF&"
            rf"\xshad2\yshad3\4a{a(WM_OPACITY * 170 / 255)}\blur3")


def ass_color(hex_rgb: str) -> str:
    return f"&H00{hex_rgb[4:]}{hex_rgb[2:4]}{hex_rgb[:2]}"


def ts(t: float) -> str:
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def subtitles(cfg: dict, words: list[dict], folder: Path, dur: float) -> Path:
    """Субтитры: по 1-2 слова, Luckiest Guy, белый с чёрной обводкой, текущее слово - бирюза.
    Хук сверху первые ~2,5 с (*слово* - бирюзой)."""
    y = SUB_Y[cfg.get("layout", "full")]
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Sub,Luckiest Guy,104,&H00FFFFFF,&H00FFFFFF,{ass_color(NAVY)},&H64000000,0,0,0,0,100,100,1,0,1,9,4,5,"
            f"{SAFE_X0},{W - SAFE_X1},0,1\n"
            f"Style: Hook,Luckiest Guy,112,&H00FFFFFF,&H00FFFFFF,{ass_color(NAVY)},&H64000000,0,0,0,0,100,100,1,0,1,8,4,8,"
            f"{SAFE_X0},{W - SAFE_X1},{HOOK_TOP},1\n"
            f"Style: WM,Luckiest Guy,{WM_FS},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,8,"
            "0,0,0,1\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    ev = [f"Dialogue: 2,{ts(0)},{ts(dur)},WM,,0,0,0,,{{{wm_tags()}}}{WM_TEXT}"]   # водяной знак - весь ролик
    hook = re.sub(r"\*(.+?)\*", lambda m: "{\\c" + ass_color(TEAL) + "}" + m.group(1).upper() + "{\\c&H00FFFFFF&}",
                  cfg["hook"].upper())
    hook_end = min(2.6, dur)
    ev.append(f"Dialogue: 1,{ts(0.15)},{ts(hook_end)},Hook,,0,0,0,,{{\\fad(80,120)}}{hook}")
    # призыв в конце - только текстом сверху, голос не трогаем (петля); решение по данным - Документы/План.md
    cta = cfg.get("cta", CTA)
    if cta:
        cta = re.sub(r"\*(.+?)\*", lambda m: "{\\c" + ass_color(TEAL) + "}" + m.group(1) + "{\\c&H00FFFFFF&}",
                     cta.upper())
        ev.append(f"Dialogue: 1,{ts(max(hook_end, dur - 1.6))},{ts(dur - 0.1)},Hook,,0,0,0,,"
                  "{\\fad(60,0)\\fscx60\\fscy60\\t(0,180,\\fscx108\\fscy108)\\t(180,300,\\fscx100\\fscy100)}" + cta)
    # группы по 2 слова (короткие - по 3), смена группы - по таймингу голоса; группа всегда в одну строку
    f_sub = font(104)
    fits = lambda g: f_sub.getlength(" ".join(x["word"].upper() for x in g)) + 18 <= SAFE_X1 - SAFE_X0
    groups, cur = [], []
    for w in words:
        if cur and not fits(cur + [w]):
            groups.append(cur)
            cur = []
        cur.append(w)
        if len(cur) == 2 and (len(cur[0]["word"]) + len(cur[1]["word"]) > 7 or cur[-1]["word"][-1:] in ".,?!"):
            groups.append(cur)
            cur = []
        elif len(cur) == 3:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    for gi, g in enumerate(groups):
        g_end = groups[gi + 1][0]["start"] if gi + 1 < len(groups) else dur
        for wi, w in enumerate(g):
            a = w["start"]
            b = min(g[wi + 1]["start"] if wi + 1 < len(g) else g_end, w["end"] + 0.4)   # пауза под картой - без субтитра
            if b - a < 0.04:
                continue
            txt = " ".join(("{\\c" + ass_color(TEAL) + "}" + x["word"].upper() + "{\\c&H00FFFFFF&}") if k == wi
                           else x["word"].upper() for k, x in enumerate(g))
            pop = "{\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)}" if wi == 0 else ""
            ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Sub,,0,0,0,,{{\\pos(540,{y})}}{pop}{txt}")
    ass = folder / "subs.ass"
    ass.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
    return ass


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_FILE), size)


def cover_windows(shots: list[dict]) -> list[tuple[float, float]]:
    """Где искать кадр обложки, по порядку (Тигран 2026-12-17: «в обложке ключевой момент ролика, не карта»):
    первый шот игры (объект), шот сразу после карты (место или предмет), потом остальные шоты игры. Карты - никогда."""
    game = [s for s in shots if s["kind"] != "map"]
    after_map = [b for a, b in zip(shots, shots[1:]) if a["kind"] == "map" and b["kind"] != "map"]
    order = []
    for s in game[:1] + after_map + game:
        if s not in order:
            order.append(s)
    return [(s["at"] + 0.15, s["at"] + s["len"] - 0.15) for s in order if s["len"] > 0.4]


def key_time(key, shots: list[dict]) -> float | None:
    """cover.key - ключевой момент в исходнике: секунда (или {"src": "src/a.mp4", "t": 47}) -> секунда ролика.
    Берётся шот, где этот момент показан; не показан (шот обрезан) - ближайший кадр того шота."""
    src, t = (key.get("src"), key["t"]) if isinstance(key, dict) else (None, key)
    game = [s for s in shots if s["kind"] != "map" and (src is None or s["src"] == src)]
    if not game:
        return None
    s = min(game, key=lambda s: 0 if s["from"] <= t <= s["to"] else min(abs(t - s["from"]), abs(t - s["to"])))
    return s["at"] + min(max(t - s["from"], 0.1), s["len"] - 0.1)


def in_map(t: float, shots: list[dict]) -> bool:
    return any(s["kind"] == "map" and s["at"] <= t < s["at"] + s["len"] for s in shots)


def best_cover_frame(folder: Path, video: Path, out: Path) -> float:
    """Кадр обложки сам (Тигран 2026-11-26: чёткий, светлый, видно, что происходит): по окнам cover_windows, каждые
    0,2 с; берётся первое окно, где есть кадр, проходящий тест 9 (`Тесты.md`), в нём - самый чёткий. Нет такого -
    лучший кадр игры по всему ролику (covers.py высветлит). Возвращает секунду кадра."""
    from check_explainer import COVER_MIN, cover_quality
    shots = json.loads((folder / "timeline.json").read_text(encoding="utf-8"))["shots"]
    tmp = folder / "cover_try.jpg"
    best = None
    for t0, t1 in cover_windows(shots):
        t = t0
        while t < t1:
            run("ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-q:v", "1", tmp)
            q = cover_quality(tmp)
            score = (all(q[k] >= COVER_MIN[k] for k in COVER_MIN), q["luma"] >= 40, q["sharp"])
            if not best or score > best[0]:
                best = (score, t)
                out.write_bytes(tmp.read_bytes())
            t += 0.2
        if best and best[0][0]:
            break
    tmp.unlink(missing_ok=True)
    return best[1]


def make_cover(cfg: dict, frame: Path, out: Path):
    """Обложка - covers.py (правила - Документы/Обложки.md): по умолчанию стиль badge - голубая рамка, бейдж,
    крупный текст (*слово* - голубым), стрелка или круг на объект; тёмный кадр высветляется.
    cover: {"text": "ANY CAR *IS YOURS*", "t": 1.6, "style": "badge", "badge": "KEY CLONER", "arrow": [x, y],
            "ring": [x, y, r], "src": "кадр.jpg" (свой чёткий кадр вместо кадра ролика),
            "key": 47 | {"src": "src/a.mp4", "t": 47} (ключевой момент - секунда исходника, где виден предмет/место)}"""
    from covers import make
    c = cfg["cover"]
    make(str(frame), str(out), c.get("style", "badge"), c["text"], c.get("badge"),
         tuple(c["arrow"]) if c.get("arrow") else None, tuple(c["ring"]) if c.get("ring") else None, c.get("size"))


def story(clip: Path, out: Path, dur: float):
    tiles = []
    for t in [i * dur / 15 for i in range(15)]:
        tmp = out.with_suffix(".tmp.jpg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1",
                        "-vf", "scale=216:-2", str(tmp)])
        if tmp.exists():
            im = Image.open(tmp).convert("RGB")
            ImageDraw.Draw(im).text((6, 4), f"{t:.1f}s", font=font(26), fill="yellow", stroke_width=3,
                                    stroke_fill="black")
            tiles.append(im)
            tmp.unlink()
    tw, th = tiles[0].size
    sheet = Image.new("RGB", (tw * 5, th * 3))
    for i, im in enumerate(tiles):
        sheet.paste(im, ((i % 5) * tw, (i // 5) * th))
    sheet.save(out, quality=85)


def loudness(p: Path) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(p), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1])


DEMUCS_PY = Path(shutil.which(os.environ.get("VF_DEMUCS_PY", "")) or os.environ.get("VF_DEMUCS_PY") or
                 Path(os.environ.get("LOCALAPPDATA", "")) / "claude-venvs" / "demucs" / "Scripts" / "python.exe")
# на сервере GitHub VF_DEMUCS_PY=python - имя ищется в PATH (до 2026-11-26 не искалось, и Demucs в облаке не работал)


def game_audio(cfg: dict, folder: Path, video: Path) -> tuple[Path, float]:
    """Звук игры без голоса стримера и музыки (game_audio.py, Demucs) и усиление, ставящее его ровно на
    GAME_UNDER LU тише голоса. Не по одной цифре на все ролики: подложка из чужих Reels (музыка, эффекты, эхо голоса)
    после Demucs в 15-25 раз громче, чем из чистого стрима, и при одинаковом усилении шумит под диктором.
    Отчёт - game_audio.json (его читает тест 13). "game_clean": false - без Demucs."""
    src = folder / "game_src.wav"
    run("ffmpeg", "-v", "error", "-y", "-i", video, "-vn", "-ac", "2", "-ar", "44100", src)
    rep_path = folder / "game_audio.json"
    out, rep = src, {"voice_removed": False}
    if cfg.get("game_clean", True) is not False and DEMUCS_PY.exists():
        out = folder / "game_clean.wav"
        run(DEMUCS_PY, "-X", "utf8", HERE / "game_audio.py", src, out, "--report", rep_path)
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        rep["removed_db"] = round(loudness(src) - loudness(out), 1)    # сколько снял Demucs (чистый стрим ~15)
        src.unlink()
    raw = loudness(out)
    target = VOICE_LUFS - cfg.get("game_under", GAME_UNDER)
    gain = -60.0 if raw < -69 else target - raw                         # тишина - не поднимать шум
    rep.update(raw_lufs=raw, gain_db=round(gain, 1), under_voice_lu=round(VOICE_LUFS - (raw + gain), 1))
    rep_path.write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    return out, gain


def mix_audio(cfg: dict, folder: Path, video: Path, wav: Path, dur: float) -> Path:
    """Голос + игра (на GAME_UNDER LU тише голоса) + звук интро + музыка MUSIC (на MUSIC_GAP LU тише голоса) ->
    ровно -14 LUFS, пик -1,5 дБ. Музыка одна на все ролики; "music" в explainer.json не читается."""
    game, game_gain = game_audio(cfg, folder, video)     # голос стримера и музыка убраны, уровень - как у k01
    ins = ["-i", str(game), "-i", str(wav), "-i", str(PORTAL_SFX), "-i", str(MUSIC)]
    fc = (f"[1:a]loudnorm=I={VOICE_LUFS}:TP=-2,aresample=48000[vo];[0:a]volume={game_gain:.2f}dB[g];"
          f"[2:a]volume={cfg.get('portal_vol', 0.5)},aresample=48000[pt];"
          f"[3:a]atrim=0:{dur:.3f},loudnorm=I={VOICE_LUFS - MUSIC_GAP}:TP=-8,aresample=48000,"
          f"afade=t=out:st={max(dur - 0.8, 0):.3f}:d=0.8[mu];")
    mix, n = "[vo][g][pt][mu]", 4
    fc += f"{mix}amix=inputs={n}:normalize=0:duration=first,atrim=0:{dur:.3f}[a]"
    pre = folder / "mix_pre.wav"
    run("ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", fc, "-map", "[a]", "-ar", "48000", "-ac", "2", pre)
    gain = -14.0 - loudness(pre)                         # второй проход: точная громкость, лимитер -1,5 дБ
    out = folder / "mix.wav"
    run("ffmpeg", "-v", "error", "-y", "-i", pre, "-af",
        f"volume={gain:.2f}dB,alimiter=limit=0.84:attack=2:release=50:level=disabled", "-ar", "48000", out)
    pre.unlink()
    game.unlink(missing_ok=True)
    return out


def cover_files(cfg: dict, folder: Path, video: Path, dur: float) -> Path:
    """cover.jpg + cover_yt.jpg. Кадр: cover.src (свой кадр, не карта) -> cover.key (ключевой момент, секунда исходника) -> cover.t (секунда
    ролика, если не на карте) -> best_cover_frame.
    Секунда кадра пишется в timeline.json ("cover_at", тест 9: обложка не с карты)."""
    tl_path = folder / "timeline.json"
    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    c, frame, at = cfg["cover"], folder / "cover_src.jpg", None
    if c.get("src") and "map/" not in c["src"]:
        frame = asset(folder, c["src"])
    elif c.get("key") is not None and key_time(c["key"], tl["shots"]) is not None:
        at = key_time(c["key"], tl["shots"])
        run("ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", video, "-frames:v", "1", "-q:v", "1", frame)
    elif c.get("t") is not None and not in_map(min(c["t"], dur - 0.5), tl["shots"]):
        at = min(c["t"], dur - 0.5)
        run("ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", video, "-frames:v", "1", "-q:v", "1", frame)
    else:
        at = best_cover_frame(folder, video, frame)
    tl["cover_at"] = None if at is None else round(at, 2)
    tl_path.write_text(json.dumps(tl, indent=1), encoding="utf-8")
    cover = folder / "cover.jpg"
    make_cover(cfg, frame, cover)
    return cover


def cover_only(cfg_path: Path):
    """Только новые обложки для уже вышедшего ролика (Тигран 2026-12-17: заменить обложки-карты на ключевой момент):
    в папке - explainer.json, words.json, check.json (длина) и исходники src/. Голос и звук не делаются."""
    folder = cfg_path.parent
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    words = json.loads((folder / "words.json").read_text(encoding="utf-8"))["words"]
    dur = json.loads((folder / "check.json").read_text(encoding="utf-8"))["info"]["duration"]
    video = build_video(cfg, folder, dur, words)
    cover_files(cfg, folder, video, dur)
    for p in list(folder.glob("seg*.mp4")) + [video]:
        p.unlink(missing_ok=True)
    print(f"ok: {folder / 'cover.jpg'}")


def main():
    cfg_path = Path(sys.argv[1]).resolve()
    if "--cover-only" in sys.argv:
        return cover_only(cfg_path)
    folder = cfg_path.parent
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    wav, words = voice(cfg, folder)                       # voice.wav и words.json - чистый голос (кэш, тест 6)
    dur = ffprobe_dur(wav) + 0.4
    video = build_video(cfg, folder, dur, words)
    ass = subtitles(cfg, words, folder, dur)
    audio = mix_audio(cfg, folder, video, wav, dur)
    out = folder / cfg.get("out", "clip.mp4")
    # обложка - кадр монтажа на cover.t, ставится последними 0,1 с (повтор сразу уходит во вспышку)
    cover = cover_files(cfg, folder, video, dur)
    fc = (f"[2:v]format=rgba,fps={FPS}[fx];[0:v][fx]overlay=0:0:eof_action=pass[b];"
          f"[b]subtitles='{ass.name}':fontsdir='{(HERE / 'fonts').as_posix().replace(':', chr(92) + ':')}'[v1];"
          f"[3:v]scale={W}:{H},format=yuv420p[cv];[v1][cv]overlay=0:0:enable='gte(t,{dur - 0.1:.3f})',"
          f"format=yuv420p[v]")
    subprocess.run(                                       # cwd = папка ролика: путь к subs.ass без двоеточий
        ["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(audio), "-i", str(asset(folder, cfg["intro"]) if cfg.get("intro") else FLASH),
         "-loop", "1", "-t", f"{dur:.3f}", "-i", str(cover), "-filter_complex", fc, "-map", "[v]", "-map", "1:a",
         "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
         "-ar", "48000", "-movflags", "+faststart", str(out)], check=True, cwd=folder)
    story(out, folder / "story.jpg", dur)
    for p in list(folder.glob("seg*.mp4")) + [audio]:
        p.unlink(missing_ok=True)
    print(f"ok: {out} ({dur:.1f} с, слов {len(words)}, {loudness(out):.1f} LUFS)")
    from check_explainer import main as check                # тесты - Документы/Тесты.md
    sys.exit(check(str(folder)))


if __name__ == "__main__":
    main()
