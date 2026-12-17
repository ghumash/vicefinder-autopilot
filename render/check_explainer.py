"""Тесты готового ролика Vice Explained. Правила - Документы/Тесты.md (номера пунктов совпадают).

Запуск: python -X utf8 check_explainer.py <папка ролика>  (сам запускается в конце make_explainer.py)
Код выхода 0 - всё прошло, 1 - есть ошибки: ролик Тиграну не показывать, пока не исправлено.
Отчёт - check.json рядом с роликом. Глазами после тестов: story.jpg и cover.jpg (п. 12).
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_explainer import (FONT_FILE, H, HOOK_LINE, HOOK_TOP, MAP_MIN, SAFE_X0, SAFE_X1, SUB_Y, W,  # noqa: E402
                            WM_TEXT, WM_Y, wm_box)

HOOK_T = (0.15, 2.6)          # хук на экране (см. subtitles в make_explainer.py)
HOOK_FS, SUB_FS = 112, 104


def watermark_problems(ass: str, dur: float) -> list[str]:
    """Тест 16: водяной знак ровно один, свой текст, с начала до конца, на месте и вне кнопок телефона."""
    ev = [ln.split(",", 9) for ln in ass.splitlines() if ln.startswith("Dialogue:") and ln.split(",", 9)[3] == "WM"]
    if len(ev) != 1:
        return [f"16. водяной знак: событий {len(ev)}, нужно 1"]
    t = lambda x: sum(float(v) * m for v, m in zip(x.split(":"), (3600, 60, 1)))
    s, e, body = t(ev[0][1]), t(ev[0][2]), ev[0][9]
    text = re.sub(r"\{.*?\}", "", body)
    bad = []
    if text != WM_TEXT:
        bad.append(f"16. водяной знак «{text}», нужно {WM_TEXT}")
    if s > 0.05 or e < dur - 0.15:
        bad.append(f"16. водяной знак не весь ролик: {s:.2f}-{e:.2f} из {dur:.2f} с")
    if rf"\pos({W // 2},{WM_Y})" not in body:
        bad.append(f"16. водяной знак не на месте (нужно по центру, y {WM_Y})")
    x0, y0, x1, y1 = wm_box()
    if x0 < SAFE_X0 or x1 > SAFE_X1 or y0 < 0.13 * H or y1 > 0.55 * H or y0 < HOOK_TOP + 3 * HOOK_LINE:
        bad.append(f"16. водяной знак под кнопками телефона или на хуке: {[x0, y0, x1, y1]}")
    return bad


def sh(cmd) -> str:
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8",
                          errors="replace").stderr


def ass_events(path: Path, style: str):
    ev = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Dialogue:") and f",{style}," in line:
            p = line.split(",", 9)
            t = lambda s: sum(float(x) * m for x, m in zip(s.split(":"), (3600, 60, 1)))
            ev.append((t(p[1]), t(p[2]), re.sub(r"\{.*?\}", "", p[9]).strip()))
    return sorted(ev)


def lines(text: str, size: int) -> int:
    """Сколько строк займёт текст в безопасной зоне (libass WrapStyle 0 - строки поровну по ширине)."""
    import math
    f = ImageFont.truetype(str(FONT_FILE), size)
    return max(1, math.ceil((f.getlength(text) + 18) / (SAFE_X1 - SAFE_X0)))


def hits(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


COVER_MIN = {"luma": 55, "contrast": 35, "sharp": 300}   # фон под текстом (Тигран 2026-11-26: видно, что происходит)
GAME_UNDER_MIN = 40   # тест 13: игра под голосом не громче, чем на 40 LU тише (k01 - 42,6; Reels без поправки - 16-28)


def cover_quality(path) -> dict:
    """Зона объекта обложки (y 1000-1640, внутри сетки 3:4): яркость 0-255, контраст (разброс яркости), резкость (дисперсия краёв)."""
    from PIL import Image, ImageFilter, ImageStat
    im = Image.open(path).convert("L").resize((1080, 1920)).crop((60, 1000, 1020, 1640))
    st = ImageStat.Stat(im)
    return {"luma": round(st.mean[0]), "contrast": round(st.stddev[0]),
            "sharp": round(ImageStat.Stat(im.filter(ImageFilter.FIND_EDGES)).var[0])}


def map_problems(shots: list[dict]) -> list[str]:
    """17. Маршрут карты доходит до конца (Тигран 2026-12-17: «не обрывался на полпути»): карта не короче MAP_MIN."""
    return [f"17. карта на экране {s['len']:.1f} с - маршрут и метка не успевают, нужно не меньше {MAP_MIN} с"
            for s in shots if s["kind"] == "map" and s["len"] < MAP_MIN - 0.05]


def ending_problems(script: str, words: list, dur: float, voice_dur: float, tail_db: float,
                    speech_db: float = -20.0) -> list[str]:
    """15. Конец со смыслом (Тигран 2026-12-05: «чтобы видео закончилось, слова не обрезались наполовину»):
    сценарий кончается законченной фразой, вся она прозвучала, голос не оборван и ролик не короче голоса."""
    errs = []
    if not script.strip().rstrip("\"')»").endswith((".", "!", "?")):
        errs.append("15. сценарий кончается без точки - фраза не закончена")
    if words and len(words) < len(script.split()):
        errs.append(f"15. прозвучало {len(words)} слов из {len(script.split())} - конец сценария потерян")
    if dur < voice_dur + 0.2:
        errs.append(f"15. ролик ({dur:.2f} с) кончается раньше голоса ({voice_dur:.2f} с + 0,2 с)")
    if tail_db > speech_db - 10:              # затухшее слово - на 13-17 дБ тише речи (vf_09, vf_10, h01, h04)
        errs.append(f"15. голос обрывается на звуке (последние 50 мс {tail_db:.0f} дБ при речи {speech_db:.0f}) - слово срезано")
    return errs


def main(folder: str) -> int:
    d = Path(folder).resolve()
    cfg = json.loads((d / "explainer.json").read_text(encoding="utf-8"))
    clip = d / cfg.get("out", "clip.mp4")
    tl = json.loads((d / "timeline.json").read_text(encoding="utf-8"))
    words = json.loads((d / "words.json").read_text(encoding="utf-8"))["words"]
    err, warn, info = [], [], {}

    # 1. формат и длина
    pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:"
                                    "format=duration", "-of", "json", str(clip)], capture_output=True, text=True).stdout)
    dur = float(pr["format"]["duration"])
    v = next((s for s in pr["streams"] if s["codec_type"] == "video"), {})
    info["duration"] = round(dur, 1)
    if (v.get("width"), v.get("height")) != (W, H):
        err.append(f"1. размер {v.get('width')}x{v.get('height')}, нужен {W}x{H}")
    if not 12 <= dur <= 35:
        err.append(f"1. длина {dur:.1f} с, нужно 12-35 с")

    # 2. субтитры не накладываются друг на друга и не висят
    subs = ass_events(d / "subs.ass", "Sub")
    for (s0, e0, t0), (s1, e1, t1) in zip(subs, subs[1:]):
        if s1 < e0 - 0.001:
            err.append(f"2. субтитры наложились: «{t0}» до {e0:.2f} с и «{t1}» с {s1:.2f} с")
    long_ = [f"«{t}» {e - s:.1f} с" for s, e, t in subs if e - s > 1.5]
    if long_:
        err.append(f"2. субтитр висит дольше 1,5 с: {long_[:3]}")

    # 3. субтитры и хук влезают в безопасную зону (хук <= 2 строк, субтитр - 1 строка)
    hook = re.sub(r"\*", "", cfg["hook"]).upper()
    hook_lines = lines(hook, HOOK_FS)
    if hook_lines > 2:
        err.append(f"3. хук в {hook_lines} строки - сократить до 2")
    wide = sorted({t for _, _, t in subs if lines(t, SUB_FS) > 1})
    if wide:
        err.append(f"3. субтитр не влезает в одну строку: {wide[:3]}")

    # 4. метка и подпись на карте не наезжают на хук и субтитры
    sub_y = SUB_Y[cfg.get("layout", "full")]
    hook_box = [SAFE_X0, HOOK_TOP, SAFE_X1, HOOK_TOP + hook_lines * 128]
    sub_box = [SAFE_X0, sub_y - 70, SAFE_X1, sub_y + 70]
    bad = set()
    for t, *box in tl["overlays"]:
        if HOOK_T[0] <= t <= HOOK_T[1] and hits(box, hook_box):
            bad.add(f"хук на {t:.1f} с")
        if any(s <= t <= e for s, e, _ in subs) and hits(box, sub_box):
            bad.add(f"субтитры на {t:.1f} с")
    if bad:
        err.append(f"4. метка карты наезжает: {sorted(bad)[:4]}")
    if any(hits(box, wm_box()) for _, *box in tl["overlays"]):
        err.append("4. метка карты заходит на водяной знак @VICEFINDER (map_fx pin_cy)")

    # 5. порядок кадров: сначала сам объект, потом карта; смена плана каждые ~2 с
    shots = tl["shots"]
    if shots and shots[0]["kind"] == "map":
        err.append("5. первый кадр - карта; сначала показываем объект (что ищем), потом карту")
    slow = [f"{s['at']:.1f} с ({s['len']:.1f} с)" for s in shots[:-1] if s["len"] > 4.5]
    if slow:
        err.append(f"5. кадр дольше 4,5 с (смена плана ~ каждые 2 с): {slow}")
    used, rep = [], []
    for s in shots:
        if s["kind"] == "src":
            if any(u["src"] == s["src"] and min(u["to"], s["to"]) - max(u["from"], s["from"]) > 0.5 for u in used):
                rep.append(f"{s['at']:.1f} с")
            used.append(s)
    if rep:
        warn.append(f"5. кусок исходника показан второй раз: {rep}")

    # 6. голос: сразу с первой секунды, без пауз, нужный темп
    vo = d / "voice.wav"
    if words and words[0]["start"] > 0.3:
        err.append(f"6. первое слово на {words[0]['start']:.2f} с - голос должен начинаться сразу")
    max_pause = cfg["voice"].get("max_pause", 0.08)
    sil = [(float(e), float(dd)) for e, dd in re.findall(
        r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)",
        sh(["ffmpeg", "-hide_banner", "-i", vo, "-af", f"silencedetect=n=-42dB:d={max_pause + 0.06}", "-f", "null",
            "-"]))]
    vdur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(vo)], capture_output=True, text=True).stdout)
    inner = [f"{e - dd:.1f} с ({dd:.2f})" for e, dd in sil if e < vdur - 0.05]
    if inner:
        err.append(f"6. паузы в голосе длиннее {max_pause + 0.06:.2f} с: {inner[:4]}")
    if words:
        wps = len(words) / max(0.1, words[-1]["end"] - words[0]["start"])
        info["wps"] = round(wps, 2)
        want = cfg["voice"].get("wps")
        if want and abs(wps - want) / want > 0.12:
            err.append(f"6. темп {wps:.2f} слова/с, задано {want}")
    wjf = Path(folder) / "words.json"                  # голос не должен «плыть»: ускорение записи ≤ ±10% (Тигран
    tempo = json.loads(wjf.read_text(encoding="utf-8")).get("tempo", 1) if wjf.exists() else 1   # 2026-11-26)
    info["voice_tempo"] = tempo
    if abs(tempo - 1) > 0.1:
        err.append(f"6. голос ускорен в {tempo} раза - тембр меняется, Kokoro должен читать сам (speed)")

    # 15. конец со смыслом: фраза целиком, голос не оборван, ролик не короче голоса
    if vo.exists():
        pcm = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(vo), "-ac", "1", "-ar", "16000", "-f", "f32le",
                                            "-"], capture_output=True).stdout, dtype=np.float32)
        fr = pcm[len(pcm) % 800:].reshape(-1, 800) if len(pcm) >= 800 else np.zeros((1, 800), np.float32)
        db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-6)
        speech = float(np.median(db[db > -50])) if (db > -50).any() else -20.0
        err += ending_problems(cfg["script"], words, dur, len(pcm) / 16000, float(db[-1]), speech)

    # 7. звук: -14 LUFS, пик, музыка
    loud = sh(["ffmpeg", "-hide_banner", "-i", clip, "-af", "ebur128=peak=true", "-f", "null", "-"])
    lufs, peak = re.findall(r"I:\s+(-?[\d.]+) LUFS", loud), re.findall(r"Peak:\s+(-?[\d.]+) dBFS", loud)
    if not lufs:
        err.append("7. нет звука")
    else:
        info["lufs"], info["true_peak"] = float(lufs[-1]), float(peak[-1]) if peak else None
        if abs(float(lufs[-1]) + 14) > 1:
            err.append(f"7. громкость {lufs[-1]} LUFS, нужно -14 ±1")
        if peak and float(peak[-1]) > -1:
            err.append(f"7. пик {peak[-1]} дБ, нужно не выше -1")
    if cfg.get("music") and not (Path(__file__).parent / cfg["music"][2:]).exists():
        err.append(f"7. нет файла музыки {cfg['music']}")
    if not cfg.get("music"):
        warn.append("7. без музыки (стандарт канала - тихая музыка под голосом)")

    # 13. звук игры под голосом - как в k01 (Тигран 2026-11-26: в роликах из Reels под диктором шум и эхо)
    ga = d / "game_audio.json"
    rep = json.loads(ga.read_text(encoding="utf-8")) if ga.exists() else {}
    if "under_voice_lu" not in rep:
        err.append("13. нет отчёта о звуке игры (game_audio.json) - собрать заново make_explainer.py")
    else:
        info["game_under_voice"] = rep["under_voice_lu"]
        if rep["under_voice_lu"] < GAME_UNDER_MIN:
            err.append(f"13. звук игры на {rep['under_voice_lu']} LU тише голоса, нужно не меньше {GAME_UNDER_MIN} "
                       f"(как в k01) - под диктором будет шум")
        if not rep.get("voice_removed"):
            err.append("13. голос стримера не убран из звука игры (нет Demucs)")
        if rep.get("removed_db", 99) < 8:
            warn.append(f"13. Demucs снял только {rep['removed_db']} дБ: в исходнике чужой монтаж (музыка, эффекты) "
                        f"- лучше кадры из стрима или клипа 1080p")

    # 14. карта - только официальная карта Rockstar с анимацией (Тигран 2026-11-26: «реальная карта GTA 6»)
    for s in tl["shots"]:
        if s["kind"] == "map" and not str(s["src"]).endswith("leonida.jpg"):
            err.append(f"14. карта {s['src']} - не официальная карта Rockstar (assets/map/leonida.jpg + map_fx)")
    err += map_problems(tl["shots"])

    # 8. картинка: нет чёрных кадров и зависаний
    bl = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", sh(
        ["ffmpeg", "-hide_banner", "-i", clip, "-vf", "blackdetect=d=0.3:pix_th=0.08", "-an", "-f", "null", "-"]))
    if bl:
        err.append(f"8. чёрный кадр: {bl[:3]}")
    fz = re.findall(r"freeze_start: ([\d.]+)", sh(
        ["ffmpeg", "-hide_banner", "-i", clip, "-t", f"{dur - 0.2:.2f}", "-vf", "freezedetect=n=0.002:d=0.8",
         "-an", "-f", "null", "-"]))
    if fz:
        err.append(f"8. картинка зависла с {fz[:3]} с")

    # 9. обложка есть и стоит последним кадром
    if not (d / "cover.jpg").exists():
        err.append("9. нет cover.jpg")
    else:
        if not (d / "cover_yt.jpg").exists():
            err.append("9. нет cover_yt.jpg (обложка YouTube, рамка отступает от краёв)")
        q = cover_quality(d / "cover.jpg")
        info["cover"] = q
        if q["luma"] < COVER_MIN["luma"] or q["contrast"] < COVER_MIN["contrast"] or q["sharp"] < COVER_MIN["sharp"]:
            err.append(f"9. фон обложки тёмный или мыльный {q} (нужно {COVER_MIN}) - другой кадр, светлее и чётче")

    # 10. whoosh - только после карты и на отмеченных стыках (не на каждой склейке)
    if len(tl["whoosh"]) > 3:
        err.append(f"10. whoosh {len(tl['whoosh'])} раз - не больше 3")

    # 16. водяной знак (Тигран 2026-12-05, как в семейном канале)
    err += watermark_problems((d / "subs.ass").read_text(encoding="utf-8"), dur)
    info["watermark"] = {"text": WM_TEXT, "box": wm_box()}

    report = {"ok": not err, "errors": err, "warnings": warn, "info": info}
    (d / "check.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"check {d.name}: {'OK' if not err else 'ОШИБКИ'} {info}")
    for e in err:
        print("  ✗", e)
    for w in warn:
        print("  !", w)
    return 0 if not err else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
