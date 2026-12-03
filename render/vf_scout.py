"""Свой поиск кадров ViceFinder (сервер GitHub, scout.yml в ghumash/vicefinder-autopilot; там лежит в render/).
ViceFinder ни от одного другого проекта не зависит (Тигран 2026-11-28): свои источники, свой релиз, свои ключи.

Источники - scout/sources.json в vicefinder-autopilot:
  клипы зрителей - лучшие клипы суток категории GTA VI на Kick и каналов из kick/twitch;
  по теме (главное для how-to, с 2026-11-28) - scout/wanted.json от редактора: [{"q": "gta 6 bugatti location", "topic": "..."}]
  -> поиск YouTube (до 3 видео до 20 мин на запрос), видео целиком в релиз «finds», кадры каждые 2 с и расшифровка.
  Если YouTube попросит вход («not a bot») - секрет VF_YT_COOKIES (cookies Google-аккаунта для скачивания);
  эфиры (VOD) Kick/Twitch с GTA - только новая часть (не больше 8 ч с конца; seen.json помнит, до какой секунды
  разобрано): громкие моменты (find_moments.py), их расшифровка и кадры.
Для каждого нового кандидата - папка scout/<id>/: info.json, transcript.txt (слова с секундами), sheet.jpg (кадр
каждую секунду с подписью времени), grid.jpg (сетка 100 px - координаты игры). Клип целиком - в релиз «finds»
этого же репозитория как <id>.mp4 (render.yml берёт его по "vf_asset"); у эфира - "url" + "section".
Запуск: python -X utf8 render/vf_scout.py [--clips N] [--vod N]  (из корня репозитория; GH_TOKEN, GROQ_API_KEY)
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from make_explainer import groq_words  # noqa: E402

REPO = Path(".").resolve()
SCOUT = REPO / "scout"
WORK = REPO / "work" / "scout"
RELEASE = "finds"
GTA = re.compile(r"gta|grand ?theft|vice ?city", re.I)
GTA6 = re.compile(r"grand theft auto vi\b|gta ?(vi|6)\b", re.I)
VOD_FRESH = timedelta(days=2)
CLIP_FRESH = timedelta(days=2)
CHUNK = 8 * 3600                    # за раз разбираем не больше 8 ч эфира (последние)
MIN_NEW = 20 * 60                   # меньше 20 мин нового - ждём следующего запуска
BLOCKED = {"ishowspeed", "adinross", "xqc"}    # страйки (правило канала)


def blocked(name: str) -> bool:
    """Имя канала без регистра, пробелов и знаков: «Adin Ross», «adin_ross» -> adinross (тест «scout: YouTube без запрещённых»)."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower()) in BLOCKED
FONT = ImageFont.truetype(str(HERE / "fonts" / "LuckiestGuy-Regular.ttf"), 28)
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}


def run(*cmd, **kw):
    kw.setdefault("timeout", 1800)                 # зависшая загрузка не должна держать очередь часами
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def load(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def known_sources() -> set[str]:
    """Ссылки, по которым ролик уже есть (в работе или выложен)."""
    s = set()
    for c in REPO.glob("jobs/*/explainer.json"):
        for src in load(c, {}).get("sources", []):
            s.update(filter(None, [src.get("url"), src.get("page")]))
    return s


def duration(f: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                                capture_output=True, text=True).stdout or 0)


def frames(video: Path, out: Path, times: list[float], label0: float = 0.0, cols: int = 6, w: int = 240):
    """Лист кадров: кадр в каждый момент times (сек файла), подпись - время + label0 (время в эфире)."""
    tiles, tmp = [], out.with_suffix(".tmp.jpg")
    for t in times:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                            "-vf", f"scale={w}:-2", str(tmp)])
        if r.returncode or not tmp.exists():
            continue
        im = Image.open(tmp).convert("RGB")
        ImageDraw.Draw(im).text((6, 4), f"{t + label0:.0f}s", font=FONT, fill="white", stroke_width=3, stroke_fill="black")
        tiles.append(im)
        tmp.unlink()
    if not tiles:
        return
    tw, th = tiles[0].size
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * th), "black")
    for i, im in enumerate(tiles):
        sheet.paste(im.resize((tw, th)), ((i % cols) * tw, (i // cols) * th))
    sheet.save(out, quality=82)


def grid(video: Path, out: Path, t: float, size: tuple[int, int] | None = None):
    """Кадр с сеткой 100 px и подписями координат (по нему редактор задаёт "game")."""
    tmp = out.with_suffix(".tmp.png")
    run("ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", tmp)
    im = Image.open(tmp).convert("RGB")
    tmp.unlink()
    if size:
        im = im.resize(size)
    d = ImageDraw.Draw(im)
    small = ImageFont.truetype(str(HERE / "fonts" / "LuckiestGuy-Regular.ttf"), 22)
    for x in range(0, im.width, 100):
        d.line([(x, 0), (x, im.height)], fill=(255, 79, 184), width=1)
        d.text((x + 3, 3), str(x), font=small, fill="yellow", stroke_width=2, stroke_fill="black")
    for y in range(0, im.height, 100):
        d.line([(0, y), (im.width, y)], fill=(255, 79, 184), width=1)
        d.text((3, y + 3), str(y), font=small, fill="yellow", stroke_width=2, stroke_fill="black")
    im.save(out, quality=85)


def transcript(audio_src: Path, out: Path, offset: float = 0.0, t0: float = 0.0, t1: float = 0.0) -> str:
    """Слова через Groq (ключ ViceFinder) -> строки «[сек] текст» (сек + offset - время в эфире)."""
    wav = WORK / "a.wav"
    cut = ["-ss", f"{t0}", "-to", f"{t1}"] if t1 else []
    run("ffmpeg", "-v", "error", "-y", *cut, "-i", audio_src, "-vn", "-ac", "1", "-ar", "16000", wav)
    try:
        words = groq_words(wav)
    except Exception as e:  # noqa: BLE001 - без расшифровки кандидат всё равно смотрится по кадрам
        print(f"  расшифровка не вышла: {e}")
        words = []
    lines, cur, start = [], [], None
    for w in words:
        start = w["start"] if start is None else start
        cur.append(w["word"].strip())
        if len(cur) >= 12 or w["word"].rstrip().endswith((".", "?", "!")):
            lines.append(f"[{start + offset:.1f}] {' '.join(cur)}")
            cur, start = [], None
    if cur:
        lines.append(f"[{start + offset:.1f}] {' '.join(cur)}")
    text = "\n".join(lines) or "(речи нет или расшифровка не вышла)"
    out.write_text(text, encoding="utf-8")
    return text


def ensure_release():
    if subprocess.run(["gh", "release", "view", RELEASE], capture_output=True).returncode:
        run("gh", "release", "create", RELEASE, "--title", RELEASE, "--notes", "Исходники поиска кадров ViceFinder (vf_scout.py)")


# ---------- клипы зрителей (Kick, Twitch) ----------
def clip_candidates(src: dict, seen: dict, known: set[str]) -> list[dict]:
    now = datetime.now(timezone.utc)
    out = []
    feeds = ["https://kick.com/api/v2/categories/grand-theft-auto-vi/clips?sort=view&time=day"]
    feeds += [f"https://kick.com/api/v2/channels/{ch}/clips?sort=view&time=day" for ch in src.get("kick", [])]
    for feed in feeds:
        try:
            clips = json.load(urllib.request.urlopen(urllib.request.Request(feed, headers=UA), timeout=30)).get("clips", [])
        except Exception as e:  # noqa: BLE001
            print(f"kick clips {feed}: {e}")
            continue
        for x in clips:
            ch = x["channel"]["slug"]
            cid = f"kc_{x['id'][-12:]}"
            url = f"https://kick.com/{ch}/clips/{x['id']}"
            ts = datetime.fromisoformat(x["created_at"].replace("Z", "+00:00"))
            if (cid in seen or blocked(ch) or not GTA6.search(x["category"]["name"])
                    or now - ts > CLIP_FRESH or url in known or any(c["id"] == cid for c in out)):
                continue
            out.append({"id": cid, "kind": "clip", "platform": "kick", "streamer": x["channel"]["username"],
                        "title": x.get("title"), "views": x.get("views") or 0, "duration_s": x.get("duration"),
                        "url": url, "dl": x["video_url"], "posted": x["created_at"]})
    for ch in src.get("twitch", []):
        r = subprocess.run(["yt-dlp", "--flat-playlist", "-J", "--playlist-end", "6",
                            f"https://www.twitch.tv/{ch}/clips?filter=clips&range=24hr"], capture_output=True, text=True,
                           timeout=180)
        if r.returncode:
            print(f"twitch clips {ch}: {r.stderr[-200:]}")
            continue
        for e in json.loads(r.stdout).get("entries", []):
            cid = f"tc_{e['id']}"
            if cid in seen or e.get("url") in known or (e.get("duration") or 0) < 8:
                continue
            j = subprocess.run(["yt-dlp", "-J", "--skip-download", e["url"]], capture_output=True, text=True, timeout=120)
            if j.returncode:
                continue
            info = json.loads(j.stdout)                # в списке нет игры и даты - смотрим сам клип
            ts = datetime.fromtimestamp(info.get("timestamp") or 0, timezone.utc)
            if not any(GTA6.search(g) for g in info.get("categories") or []) or now - ts > CLIP_FRESH:
                seen[cid] = "not-gta6-or-old"
                continue
            out.append({"id": cid, "kind": "clip", "platform": "twitch", "streamer": info.get("channel") or ch,
                        "title": info.get("title"), "views": info.get("view_count") or 0,
                        "duration_s": info.get("duration"), "url": e["url"], "dl": e["url"], "posted": ts.isoformat()})
    return sorted(out, key=lambda c: c["views"], reverse=True)


# ---------- по теме (YouTube) ----------
def yt_cookies() -> list[str]:
    """Вход YouTube для скачивания: VF_YT_COOKIES (Netscape cookies) -> файл -> аргументы yt-dlp."""
    c = os.environ.get("VF_YT_COOKIES", "").strip()
    if not c:
        return []
    f = WORK / "yt_cookies.txt"
    WORK.mkdir(parents=True, exist_ok=True)
    f.write_text(c + chr(10), encoding="utf-8")
    return ["--cookies", str(f)]


def wanted_candidates(seen: dict, known: set[str], limit: int = 9) -> list[dict]:
    """Поиск YouTube по scout/wanted.json. Запрос помечается «искали» (q:...) только когда его находки взяты в этот
    запуск: набрали limit - остальные запросы ждут следующего (2026-12-03: искали все 64, брали 9, остальное терялось)."""
    out = []
    for w in load(SCOUT / "wanted.json", []):
        if len(out) >= limit:
            break
        q = w.get("q", "").strip()
        if not q or seen.get(f"q:{q}"):
            continue
        r = subprocess.run(["yt-dlp", "--flat-playlist", "-J", f"ytsearch8:{q}"], capture_output=True, text=True, timeout=180)
        if r.returncode:
            print(f"youtube search «{q}»: {r.stderr[-300:]}")
            continue
        n = 0
        for e in json.loads(r.stdout).get("entries", []):
            url = f"https://www.youtube.com/watch?v={e['id']}"
            cid = f"yt_{e['id']}"
            dur = e.get("duration") or 0
            if cid in seen or url in known or not 20 <= dur <= 1200 or blocked(e.get("channel")):
                continue
            out.append({"id": cid, "kind": "video", "platform": "youtube", "streamer": e.get("channel") or e.get("uploader"),
                        "title": e.get("title"), "views": e.get("view_count") or 0, "duration_s": dur, "url": url,
                        "dl": url, "query": q, "topic": w.get("topic")})
            n += 1
            if n >= 3 or len(out) >= limit:
                break
        if len(out) < limit or n >= 3:               # запрос не дочитан из-за лимита - повторить в следующий запуск
            seen[f"q:{q}"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return out


def prep_clip(c: dict) -> dict:
    """Клип -> 1920x1080, кадры, расшифровка, сетка; файл - в релиз «finds» (vf_asset)."""
    d = SCOUT / c["id"]
    d.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    video, raw = WORK / f"{c['id']}.mp4", WORK / f"{c['id']}_raw.mp4"
    run("yt-dlp", "-q", "--no-warnings", *(yt_cookies() if c["platform"] == "youtube" else []),
        "-f", "bv*[height<=1080][vcodec^=avc1]+ba/bv*[height<=1080]+ba/b", "--merge-output-format", "mp4",
        "-o", raw, c.pop("dl"))                     # YouTube отдаёт видео и звук отдельно - склеиваем
    run("ffmpeg", "-v", "error", "-y", "-i", raw, "-vf",
        "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30",
        "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-c:a", "aac", "-ar", "48000", video)
    raw.unlink(missing_ok=True)
    dur = duration(video)
    c.update(duration_s=round(dur, 1), size=[1920, 1080], vf_asset=f"{c['id']}.mp4")
    transcript(video, d / "transcript.txt", t1=min(dur, 600))   # Groq берёт файл до 25 МБ (~13 мин wav)
    step = max(1.0, dur / 48) if c["kind"] == "clip" else 2.0     # видео по теме - кадр каждые 2 с (ищем само место)
    frames(video, d / "sheet.jpg", [i * step for i in range(int(dur / step))], cols=8, w=180)
    grid(video, d / "grid.jpg", min(dur / 3, dur - 0.5))
    run("gh", "release", "upload", RELEASE, video, "--clobber")
    return c


# ---------- эфиры (Kick / Twitch) ----------
def vod_part(base: str, hours: float, seen: dict) -> tuple[float, float] | None:
    """Какой кусок эфира разбирать: от разобранного (или последние 8 ч) до конца; None - нового мало."""
    dur = hours * 3600
    until = seen.get(base, {}).get("until", 0) if isinstance(seen.get(base), dict) else 0
    t0 = max(until, dur - CHUNK, 0)
    return (round(t0), round(dur)) if dur - t0 >= MIN_NEW else None


def vod_candidates(src: dict, seen: dict, known: set[str]) -> list[dict]:
    now = datetime.now(timezone.utc)
    out = []
    for ch in src.get("kick", []):
        try:
            vids = json.load(urllib.request.urlopen(urllib.request.Request(
                f"https://kick.com/api/v2/channels/{ch}/videos", headers=UA), timeout=30))
        except Exception as e:  # noqa: BLE001
            print(f"kick {ch}: {e}")
            continue
        for v in vids:
            base = f"kick_{v['video']['uuid'][:8]}"
            ts = datetime.fromisoformat(v["created_at"]).replace(tzinfo=timezone.utc)
            gta = GTA.search(json.dumps(v.get("categories", [])) + v.get("session_title", ""))
            part = vod_part(base, (v.get("duration") or 0) / 3_600_000, seen)
            if not gta or now - ts > VOD_FRESH or not part or v["source"] in known:
                continue
            out.append({"id": f"{base}_{part[0] // 60}m", "base": base, "kind": "vod", "streamer": ch,
                        "platform": "kick", "title": v.get("session_title"), "t0": part[0], "t1": part[1],
                        "page": f"https://kick.com/{ch}/videos/{v['video']['uuid']}", "url": v["source"],
                        "posted": v["created_at"], "views": v.get("views")})
    for ch in src.get("twitch", []):
        r = subprocess.run(["yt-dlp", "--flat-playlist", "-J", "--playlist-end", "2",
                            f"https://www.twitch.tv/{ch}/videos?filter=archives&sort=time"], capture_output=True, text=True,
                           timeout=180)
        if r.returncode:
            print(f"twitch {ch}: {r.stderr[-300:]}")
            continue
        for e in json.loads(r.stdout).get("entries", []):
            vid = e["id"].lstrip("v")
            base, url = f"tw_{vid}", f"https://www.twitch.tv/videos/{vid}"
            part = vod_part(base, (e.get("duration") or 0) / 3600, seen)
            if not GTA.search(e.get("title") or "") or not part:
                continue
            out.append({"id": f"{base}_{part[0] // 60}m", "base": base, "kind": "vod", "streamer": ch,
                        "platform": "twitch", "title": e.get("title"), "t0": part[0], "t1": part[1],
                        "page": url, "url": url})
            break                                    # у канала - только последний эфир с новым куском
    return out


def prep_vod(c: dict) -> dict:
    """Громкие окна новой части эфира -> по каждому: расшифровка и кадры (720p кусок с запасом 15 с).
    В ролик кусок эфира берётся по "url" + "section" (render.yml качает сам)."""
    d, w = SCOUT / c["id"], WORK / c["id"]
    d.mkdir(parents=True, exist_ok=True)
    w.mkdir(parents=True, exist_ok=True)
    t0, t1 = c["t0"], c["t1"]
    run(sys.executable, "-X", "utf8", HERE / "find_moments.py", c["url"], "--out", w / "moments.json",
        "--top", "10", "--workdir", w, "--from", t0, "--to", t1)
    moments = load(w / "moments.json", [])
    moments = moments.get("moments", moments) if isinstance(moments, dict) else moments
    audio = next(p for p in w.glob("audio*") if not p.name.endswith(".part") and p.suffix != ".json")
    c["windows"] = []
    for i, m in enumerate(moments, 1):
        s0, e0 = max(0, m["start"] - 15), m["end"] + 15
        sec = w / f"w{i}.mp4"
        r = subprocess.run(["yt-dlp", "-q", "--no-warnings", "-f", "b[height<=720]/bv[height<=720]+ba/worst",
                            "--download-sections", f"*{s0:.0f}-{e0:.0f}", "-o", str(sec), c["url"]], timeout=600)
        if r.returncode or not sec.exists():
            continue
        text = transcript(audio, d / f"w{i}.txt", offset=s0, t0=s0 - t0, t1=e0 - t0)   # звук начинается с t0
        frames(sec, d / f"w{i}.jpg", [t for t in range(0, int(e0 - s0), 2)], label0=s0, cols=6, w=320)
        if not (d / "grid.jpg").exists():
            grid(sec, d / "grid.jpg", 5, size=(1920, 1080))
        c["windows"].append({"n": i, "start": round(s0, 1), "end": round(e0, 1), "score": m.get("score"),
                             "sheet": f"w{i}.jpg", "text": f"w{i}.txt", "first_words": text[:160]})
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wanted", type=int, default=9, help="сколько видео по теме (scout/wanted.json) за запуск")
    ap.add_argument("--clips", type=int, default=6, help="сколько клипов подготовить за запуск")
    ap.add_argument("--vod", type=int, default=1, help="сколько эфиров (новых кусков) разобрать за запуск")
    a = ap.parse_args()
    src = load(SCOUT / "sources.json", {})
    seen = load(SCOUT / "seen.json", {})
    index = load(SCOUT / "index.json", {})
    known = known_sources()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ensure_release()

    def safe(fn, *args):                            # один источник упал или завис - остальные работают
        try:
            return fn(*args)
        except Exception as e:  # noqa: BLE001
            print(f"{fn.__name__}: {e}")
            return []
    todo = (safe(wanted_candidates, seen, known, a.wanted)[:a.wanted] + safe(clip_candidates, src, seen, known)[:a.clips]
            + safe(vod_candidates, src, seen, known)[:a.vod])
    print(f"новых кандидатов: {len(todo)}")
    started = datetime.now(timezone.utc)
    for c in todo:
        if datetime.now(timezone.utc) - started > timedelta(minutes=70):
            print("время вышло - остальное в следующий запуск")
            break
        print(f"- {c['id']} {c.get('streamer')} {c.get('page') or c['url']}")
        try:
            c = prep_vod(c) if c["kind"] == "vod" else prep_clip(c)
            c["status"] = "new"
        except Exception as e:  # noqa: BLE001
            print(f"  не вышло: {e}")
            c = {**{k: v for k, v in c.items() if k != "dl"}, "status": "error", "error": str(e)[:300]}
        c["found"] = now
        save(SCOUT / c["id"] / "info.json", c)
        index[c["id"]] = {"status": c["status"], "found": now, "url": c.get("page") or c["url"]}
        seen[c["id"]] = now
        if c.get("base"):                            # эфир: запомнить, до какой секунды разобран
            seen[c["base"]] = {"until": c["t1"], "at": now}
        shutil.rmtree(WORK / c["id"], ignore_errors=True)
        (WORK / f"{c['id']}.mp4").unlink(missing_ok=True)
    save(SCOUT / "seen.json", seen)
    save(SCOUT / "index.json", index)


if __name__ == "__main__":
    main()
