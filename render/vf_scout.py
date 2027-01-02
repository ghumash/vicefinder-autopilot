"""Свой поиск кадров ViceFinder (сервер GitHub, scout.yml в ghumash/vicefinder-autopilot; там лежит в render/).
ViceFinder ни от одного другого проекта не зависит (Тигран 2026-11-28): свои источники, свой релиз, свои ключи.

Источники - scout/sources.json в vicefinder-autopilot:
  клипы зрителей - лучшие клипы суток категории GTA VI на Kick и каналов из kick/twitch;
  по теме (главное для how-to, с 2026-11-28) - scout/wanted.json от редактора: [{"q": "gta 6 bugatti location", "topic": "..."}]
  -> поиск YouTube (до 3 видео до 20 мин на запрос), видео целиком в релиз «finds», кадры каждые 2 с и расшифровка.
  Если YouTube попросит вход («not a bot») - секрет VF_YT_COOKIES (cookies Google-аккаунта для скачивания);
  эфиры (VOD) Kick/Twitch с GTA - только новая часть (не больше 8 ч с конца; seen.json помнит, до какой секунды
  разобрано): громкие моменты (find_moments.py), их расшифровка и кадры.
  эфиры по темам (главное с 2026-12-04: YouTube не пускает серверы GitHub даже со входом) - облако само берёт
  эфиры GTA 6 (Kick: кто сейчас стримит GTA VI, сюжет/100%/без комментариев первыми; Twitch: каналы из sources.json),
  переводит звук в текст кусками (scout/streams/<эфир>.txt), ищет там слова тем из wanted.json ("keys") и скачивает
  только найденный кусок (kind: streamhit, id sh_...) -> как клип: релиз «finds», кадры каждые 2 с, расшифровка;
  спрос - раз в день подсказки поиска YouTube (scout/demand.json: что люди ищут про GTA 6).
  Reels-гайды Instagram (с 2026-12-04, Тигран одобрил список) - авторы из sources.json «instagram» через API Meta
  Business Discovery (свой ключ VF_IG_TOKEN, свой аккаунт @vicefinder = VF_IG_USER_ID): только свежие (IG_FRESH, 3 дня -
  запас всегда свежий, ничего не копим впрок), с GTA 6 в подписи; видео вертикальное 1080x1920 (size, box на весь кадр).
Для каждого нового кандидата - папка scout/<id>/: info.json, transcript.txt (слова с секундами), sheet.jpg (кадр
каждую секунду с подписью времени), grid.jpg (сетка 100 px - координаты игры). Клип целиком - в релиз «finds»
этого же репозитория как <id>.mp4 (render.yml берёт его по "vf_asset"); у эфира - "url" + "section".
Запуск: python -X utf8 render/vf_scout.py [--hits N] [--index-min M] [--clips N] [--ig N] [--vod N] [--wanted N]
(из корня репозитория; GH_TOKEN, GROQ_API_KEY, VF_IG_TOKEN, VF_IG_USER_ID)
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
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
IG_FRESH = timedelta(days=3)                     # Reels не старше 3 дней: запас свежий, впрок не копим (Тигран 2026-12-04)
IG_API = "https://graph.facebook.com/v21.0"
CHUNK = 8 * 3600                    # за раз разбираем не больше 8 ч эфира (последние)
MIN_NEW = 20 * 60                   # меньше 20 мин нового - ждём следующего запуска
BLOCKED = {"ishowspeed", "adinross", "xqc"}    # страйки (правило канала)
STREAMS = SCOUT / "streams"                      # расшифровки эфиров: <эфир>.txt + index.json (до какой секунды)
POOL_FRESH = timedelta(days=7)                  # эфиры не старше недели
INDEX_CHUNK = 30 * 60                           # за раз у одного эфира переводим в текст не больше 30 мин
PIECE = 10 * 60                                 # кусок звука для Groq (файл до 25 МБ)
HIT_BEFORE, HIT_AFTER = 60, 120                 # кусок эфира вокруг найденного слова, с
TOPIC_MAX = 4                                   # кусков эфиров на одну тему всего (дальше хватит)
STORY = re.compile(r"100 ?%|walk ?through|story|chapter|mission|no ?(commentary|mic|talking)|first time|playthrough"
                   r"|part \d|easter egg|guide|completion|full game|blind|explor", re.I)
STOP = set("gta 6 vi how to get find where is the a an in location locations of and for what unlock beat best all "
           "fast easy guide".split())
KICK_LIVE = "https://kick.com/stream/livestreams/en?page={}&limit=24&subcategory=grand-theft-auto-vi&sort=desc"
NOISE = re.compile(r"leak|release|trailer|when|price|preorder|pre-order|preload|download|mobile|apk|vs|gta ?5|"
                   r"reaction|news|rumou?r|map size|pc requirements|ps5 pro", re.I)   # не how-to
HOWTO = re.compile(r"how to|where (to|is|are)|location|find|get |getting|free|unlock|secret|hidden|rare|guide|tutorial"
                   r"|money|cash|million|\$\d|spawn|easter egg|\btips?\b|mission|\bbeat\b|complete", re.I)   # подпись how-to
OTHER_GAME = re.compile(r"warzone|call of duty|cod|fortnite|apex|gta ?online|gta ?5|gta ?v|gtav|red dead|rdr ?2|"
                        r"minecraft|roblox|cyberpunk", re.I)   # у одобренных авторов: подпись без «GTA 6», но про другую игру
FUN = re.compile(r"funny|\blol\b|lmao|😂|🤣|meme|\bfails?\b|troll|prank|ragdoll|chaos|\bvs\b|reaction|\bedit\b", re.I)  # не how-to
SUGGEST = "https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=en&q="
DEMAND_PREFIXES = ["gta 6 how to ", "gta 6 where to find ", "gta 6 where is ", "gta 6 how to get ",
                   "gta 6 how to unlock ", "gta 6 secret ", "gta 6 location ", "gta 6 mission "]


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
    text = "\n".join(word_lines(words, offset)) or "(речи нет или расшифровка не вышла)"
    out.write_text(text, encoding="utf-8")
    return text


def word_lines(words: list[dict], offset: float = 0.0) -> list[str]:
    """Слова Groq -> строки «[сек] текст» (до 12 слов или до конца фразы; сек + offset)."""
    lines, cur, start = [], [], None
    for w in words:
        start = w["start"] if start is None else start
        cur.append(w["word"].strip())
        if len(cur) >= 12 or w["word"].rstrip().endswith((".", "?", "!")):
            lines.append(f"[{start + offset:.1f}] {' '.join(cur)}")
            cur, start = [], None
    if cur:
        lines.append(f"[{start + offset:.1f}] {' '.join(cur)}")
    return lines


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


# ---------- Reels-гайды Instagram (API Meta Business Discovery) ----------
def gta6_caption(cap: str) -> bool:
    """Reels одобренного автора - про GTA 6: «GTA 6» в подписи или подпись без другой игры (2026-12-05: у @xpzup
    10 гайдов из 11 без слов «GTA 6» в подписи - «Bunker Code 3612» - и все отсеивались)."""
    return bool(GTA6.search(cap)) or not OTHER_GAME.search(cap)


def ig_candidates(src: dict, seen: dict, known: set[str], fetch=None) -> list[dict]:
    """Свежие Reels авторов из sources.json «instagram» и «instagram_howto» (у тех - только how-to по подписи)
    (только бизнес/авторские аккаунты - их читает API).
    fetch(username) -> список media (подменяется в тестах)."""
    tok, me = os.environ.get("VF_IG_TOKEN", "").strip(), os.environ.get("VF_IG_USER_ID", "").strip()
    if fetch is None:
        if not tok or not me:
            print("instagram: нет VF_IG_TOKEN / VF_IG_USER_ID - пропускаю")
            return []
        fields = ("media.limit(15){id,caption,media_type,media_product_type,media_url,permalink,timestamp,"
                  "like_count,comments_count}")

        def fetch(u):
            q = urllib.parse.urlencode({"fields": f"business_discovery.username({u}){{{fields}}}", "access_token": tok})
            return get_json(f"{IG_API}/{me}?{q}")["business_discovery"]["media"]["data"]
    now = datetime.now(timezone.utc)
    out = []
    mixed = set(src.get("instagram_howto", []))          # авторы, у которых и смешное: берём только how-to (Тигран 2026-12-04)
    for u in [*src.get("instagram", []), *sorted(mixed)]:
        try:
            media = fetch(u)
        except Exception as e:  # noqa: BLE001
            print(f"instagram {u}: {str(e)[:200]}")
            continue
        for m in media:
            cid = f"ig_{m['id']}"
            ts = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
            if (cid in seen or m.get("media_type") != "VIDEO" or not m.get("media_url") or now - ts > IG_FRESH
                    or m.get("permalink") in known or not gta6_caption(m.get("caption") or "")):
                continue
            cap = m.get("caption") or ""
            if u in mixed and (not HOWTO.search(cap) or FUN.search(cap) or NOISE.search(cap)):
                seen[cid] = "not-howto"
                continue
            out.append({"id": cid, "kind": "clip", "platform": "instagram", "streamer": u,
                        "title": (m.get("caption") or "").split(chr(10))[0][:150], "views": m.get("like_count") or 0,
                        "url": m["permalink"], "dl": m["media_url"], "posted": ts.isoformat()})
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
    sec = ["--download-sections", f"*{c['section'][0]}-{c['section'][1]}"] if c.get("section") else []
    if c["platform"] == "instagram":               # прямая ссылка на файл Reels (API Meta)
        urllib.request.urlretrieve(c.pop("dl"), raw)
    else:
        run("yt-dlp", "-q", "--no-warnings", *(yt_cookies() if c["platform"] == "youtube" else []), *sec,
            "-f", "bv*[height<=1080][vcodec^=avc1]+ba/bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format",
            "mp4", "-o", raw, c.pop("dl"))           # YouTube отдаёт видео и звук отдельно - склеиваем
    w, h = (1080, 1920) if c["platform"] == "instagram" else (1920, 1080)   # Reels - вертикальные, без полос
    run("ffmpeg", "-v", "error", "-y", "-i", raw, "-vf",
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=30",
        "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-c:a", "aac", "-ar", "48000", video)
    raw.unlink(missing_ok=True)
    dur = duration(video)
    c.update(duration_s=round(dur, 1), size=[w, h], vf_asset=f"{c['id']}.mp4")
    if h > w:
        c["box"] = [0, 0, w, h]                      # для explainer.json: игра - весь кадр (вертикальный)
    transcript(video, d / "transcript.txt", t1=min(dur, 600))   # Groq берёт файл до 25 МБ (~13 мин wav)
    step = max(1.0, dur / 48) if c["kind"] == "clip" else 2.0     # видео по теме - кадр каждые 2 с (ищем само место)
    frames(video, d / "sheet.jpg", [i * step for i in range(int(dur / step))], cols=8, w=180)
    grid(video, d / "grid.jpg", min(dur / 3, dur - 0.5))
    run("gh", "release", "upload", RELEASE, video, "--clobber")
    return c


# ---------- что ищут люди (подсказки поиска YouTube) ----------
def get_json(url: str, timeout: int = 30):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout))


def demand(seen: dict) -> list[str]:
    """Раз в день: подсказки поиска YouTube по началам how-to запросов -> scout/demand.json (чем выше и чаще
    подсказка, тем больше её ищут). Редактор берёт отсюда темы и слова (keys) для wanted.json."""
    today = datetime.now(timezone.utc).date().isoformat()
    if str(seen.get("demand_at", ""))[:10] == today:
        return []
    score: dict[str, int] = {}
    for p in DEMAND_PREFIXES:
        for suf in [""] + list("abcdefghijklmnopqrstuvwxyz"):
            try:
                r = get_json(SUGGEST + urllib.parse.quote(p + suf), timeout=15)
            except Exception:  # noqa: BLE001 - одна подсказка не пришла - остальные есть
                continue
            for rank, q in enumerate(r[1] if isinstance(r, list) and len(r) > 1 else []):
                q = q.strip().lower()
                if GTA6.search(q) and not NOISE.search(q):
                    score[q] = score.get(q, 0) + 10 - min(rank, 9)
    if not score:
        return []
    top = sorted(score, key=lambda q: (-score[q], q))
    save(SCOUT / "demand.json", {"date": today, "source": "подсказки поиска YouTube (suggestqueries, ds=yt)",
                                 "queries": [{"q": q, "score": score[q]} for q in top]})
    seen["demand_at"] = today
    return top


# ---------- эфиры по темам: перевод в текст и поиск слов ----------
TWITCH_GQL = "https://gql.twitch.tv/gql"
TWITCH_CLIENT = "kimne78kx3ncx6brgo4mv6wki5h1ko"   # публичный Client-ID сайта Twitch (им же ходит yt-dlp), не наш ключ
TWITCH_CAT = ('{ game(name: "Grand Theft Auto VI") { videos(first: 30, types: [ARCHIVE], languages: ["en"], sort: VIEWS) '
              '{ edges { node { id title lengthSeconds createdAt viewCount owner { login } } } } } }')


def twitch_category(post=None) -> list[dict]:
    """Свежие записи эфиров из категории Grand Theft Auto VI (английские), кто бы ни стримил. 2026-12-18: стримеры
    из sources.json ушли в другие игры - 5 дней 0 эфиров; по категории их десятки, в названии GTA может и не быть."""
    def default(body: bytes) -> dict:
        req = urllib.request.Request(TWITCH_GQL, data=body, headers={**UA, "Client-ID": TWITCH_CLIENT, "Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=30))
    now = datetime.now(timezone.utc)
    data = (post or default)(json.dumps({"query": TWITCH_CAT}).encode())
    out = []
    for e in ((((data.get("data") or {}).get("game") or {}).get("videos") or {}).get("edges") or []):
        v = e["node"]
        ch = (v.get("owner") or {}).get("login") or ""
        ts = datetime.fromisoformat(v["createdAt"].replace("Z", "+00:00"))
        if not ch or blocked(ch) or now - ts > POOL_FRESH or (v.get("lengthSeconds") or 0) < 1800:
            continue
        out.append({"base": f"tw_{v['id']}", "platform": "twitch", "streamer": ch, "title": v.get("title"),
                    "url": f"https://www.twitch.tv/videos/{v['id']}", "page": f"https://www.twitch.tv/videos/{v['id']}",
                    "duration": v.get("lengthSeconds") or 0, "prio": v.get("viewCount") or 0})
    return out


def stream_pool(src: dict) -> list[dict]:
    """Эфиры GTA 6 для перевода в текст. Twitch - story_twitch (проходят сюжет, первыми) и twitch из sources.json;
    Kick - кто сейчас стримит GTA VI по-английски + kick/story_kick (с 2026-12 Kick не отдаёт запись эфира без
    входа - source пустой, такие пропускаем; вернёт - заработает само)."""
    now = datetime.now(timezone.utc)
    kick = {}                                          # канал -> приоритет
    for page in (1, 2):
        try:
            live = get_json(KICK_LIVE.format(page)).get("data", [])
        except Exception as e:  # noqa: BLE001
            print(f"kick live: {e}")
            break
        for x in live:
            slug = x["channel"]["slug"]
            if blocked(slug) or (x.get("language") or "en").lower()[:2] != "en":   # is_mature у GTA - всегда
                continue
            kick[slug] = max(kick.get(slug, 0), (x.get("viewer_count") or 0) * (3 if STORY.search(x.get("session_title") or "") else 1))
    for ch in src.get("story_kick", []):
        kick[ch] = 10 ** 9
    for ch in src.get("kick", []):
        kick.setdefault(ch, 0)
    pool = []
    for ch in sorted(kick, key=kick.get, reverse=True)[:12]:
        try:
            vids = get_json(f"https://kick.com/api/v2/channels/{ch}/videos")
        except Exception as e:  # noqa: BLE001
            print(f"kick {ch}: {e}")
            continue
        for v in vids[:4]:
            cats = " ".join(c.get("name", "") for c in v.get("categories") or [])
            ts = datetime.fromisoformat(v["created_at"].replace("Z", "+00:00"))
            ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
            if v.get("is_live") or not v.get("source") or not GTA6.search(cats) or now - ts > POOL_FRESH:
                continue
            pool.append({"base": f"kick_{v['video']['uuid'][:8]}", "platform": "kick", "streamer": ch,
                         "title": v.get("session_title"), "url": v["source"], "duration": (v.get("duration") or 0) / 1000,
                         "page": f"https://kick.com/{ch}/videos/{v['video']['uuid']}", "prio": kick[ch]})
    for ch in src.get("story_twitch", []) + src.get("twitch", []):
        if blocked(ch):
            continue
        r = subprocess.run(["yt-dlp", "--flat-playlist", "-J", "--playlist-end", "3",
                            f"https://www.twitch.tv/{ch}/videos?filter=archives&sort=time"], capture_output=True, text=True,
                           timeout=180)
        if r.returncode:
            print(f"twitch {ch}: {r.stderr[-200:]}")
            continue
        for e in json.loads(r.stdout).get("entries", []):
            if not GTA.search(e.get("title") or ""):
                continue
            vid = e["id"].lstrip("v")
            pool.append({"base": f"tw_{vid}", "platform": "twitch", "streamer": ch, "title": e.get("title"),
                         "url": f"https://www.twitch.tv/videos/{vid}", "page": f"https://www.twitch.tv/videos/{vid}",
                         "duration": e.get("duration") or 0, "prio": 10 ** 9 if ch in src.get("story_twitch", []) else 0})
    try:
        have = {v["base"] for v in pool}
        pool += [v for v in twitch_category() if v["base"] not in have]
    except Exception as e:  # noqa: BLE001
        print(f"twitch категория GTA VI: {e}")
    for v in pool:                                     # сюжет/100%/без комментариев в названии эфира - первыми
        v["prio"] = v["prio"] * (3 if STORY.search(v.get("title") or "") else 1)
    return sorted(pool, key=lambda v: v["prio"], reverse=True)


def listen(url: str, t0: float, t1: float) -> list[str]:
    """Звук эфира t0..t1 -> строки «[сек эфира] текст» (Groq кусками по PIECE)."""
    w = WORK / "listen"
    shutil.rmtree(w, ignore_errors=True)
    w.mkdir(parents=True)
    run("yt-dlp", "-q", "--no-warnings", "-f", "ba/worst", "--download-sections", f"*{t0:.0f}-{t1:.0f}",
        "-o", w / "a.%(ext)s", url, timeout=1200)
    audio = next(p for p in w.glob("a.*") if not p.name.endswith(".part"))
    lines = []
    for k in range(0, int(t1 - t0), PIECE):
        wav = w / f"p{k}.wav"
        run("ffmpeg", "-v", "error", "-y", "-ss", k, "-t", PIECE, "-i", audio, "-vn", "-ac", "1", "-ar", "16000", wav)
        if wav.stat().st_size < 64_000:              # тишина или конец звука
            continue
        lines += word_lines(groq_words(wav), offset=t0 + k)
    shutil.rmtree(w, ignore_errors=True)
    return lines


def index_streams(pool: list[dict], minutes: float) -> float:
    """Перевести в текст следующие куски эфиров (всего не больше minutes мин за запуск). Возвращает минуты."""
    meta = load(STREAMS / "index.json", {})
    budget, done = minutes * 60, 0.0
    for v in pool:
        if budget < 5 * 60:
            break
        m = meta.setdefault(v["base"], {"until": 0})
        m.update({k: v[k] for k in ("platform", "streamer", "title", "url", "page", "duration")})
        t0 = m.get("until", 0)
        if v["duration"] - t0 < 5 * 60 or m.get("errors", 0) >= 3:
            continue
        t1 = min(v["duration"], t0 + min(INDEX_CHUNK, budget))
        print(f"перевод в текст: {v['base']} {v['streamer']} {t0 / 60:.0f}-{t1 / 60:.0f} мин")
        try:
            lines = listen(v["url"], t0, t1)
        except urllib.error.HTTPError as e:
            print(f"  Groq: {e.code} - на этот запуск хватит")
            if e.code == 429:
                break
            m["errors"] = m.get("errors", 0) + 1
            continue
        except Exception as e:  # noqa: BLE001
            print(f"  не вышло: {str(e)[:200]}")
            m["errors"] = m.get("errors", 0) + 1
            continue
        STREAMS.mkdir(parents=True, exist_ok=True)
        with open(STREAMS / f"{v['base']}.txt", "a", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in lines))
        m["until"], m["at"] = round(t1), datetime.now(timezone.utc).isoformat(timespec="seconds")
        budget -= t1 - t0
        done += t1 - t0
    save(STREAMS / "index.json", meta)
    return done / 60


def topic_keys(w: dict) -> list[str]:
    """Слова темы для поиска в эфирах: "keys" от редактора, иначе - тема без общих слов («gta 6 snap gun location» -> snap gun)."""
    keys = [k.strip().lower() for k in w.get("keys") or [] if k.strip()]
    if keys:
        return keys
    words = [x for x in re.findall(r"[a-z0-9'-]+", (w.get("topic") or w.get("q") or "").lower()) if x not in STOP]
    return [" ".join(words)] if words else []


def norm_text(t: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", t.lower()).strip() + " "


def find_keys(text: str, keys: list[str], gap: float = 180) -> list[tuple[float, str]]:
    """Моменты расшифровки, где звучит одна из фраз keys (строка + следующая - фраза может переноситься).
    Совпадения ближе gap секунд к предыдущему - один момент."""
    rows = [(float(m.group(1)), m.group(2)) for m in re.finditer(r"^\[(\d+(?:\.\d+)?)\] (.*)$", text, re.M)]
    want = [norm_text(k) for k in keys if k.strip()]
    hits, last = [], -1e9
    for i, (t, line) in enumerate(rows):
        both = norm_text(line + " " + (rows[i + 1][1] if i + 1 < len(rows) else ""))
        if t - last >= gap and any(k in both for k in want):
            hits.append((t, line))
            last = t
    return hits


def topic_hits(seen: dict, known: set[str], limit: int = 4) -> list[dict]:
    """Темы из wanted.json -> куски эфиров, где звучат их слова (по одному на эфир и тему, не больше TOPIC_MAX на тему)."""
    meta = load(STREAMS / "index.json", {})
    out = []
    for w in load(SCOUT / "wanted.json", []):
        keys, topic = topic_keys(w), w.get("topic") or w.get("q")
        if not keys or seen.get(f"t:{topic}", 0) >= TOPIC_MAX:
            continue
        for base, m in meta.items():
            f = STREAMS / f"{base}.txt"
            if not f.exists() or m.get("page") in known or blocked(m.get("streamer")):
                continue
            for t, line in find_keys(f.read_text(encoding="utf-8"), keys):
                cid = f"sh_{base}_{int(t) // 60}m"
                if cid in seen or any(o["id"] == cid for o in out):
                    continue
                s0, s1 = max(0, round(t - HIT_BEFORE)), round(min(m.get("duration") or t + HIT_AFTER, t + HIT_AFTER))
                out.append({"id": cid, "kind": "streamhit", "platform": m["platform"], "streamer": m["streamer"],
                            "title": m.get("title"), "url": m["page"], "dl": m["url"], "section": [s0, s1],
                            "hit_s": round(t, 1), "hit_text": line, "topic": topic, "keys": keys, "query": w.get("q")})
                seen[f"t:{topic}"] = seen.get(f"t:{topic}", 0) + 1
                break                                  # из одного эфира на тему - один кусок
            if len(out) >= limit or seen.get(f"t:{topic}", 0) >= TOPIC_MAX:
                break
        if len(out) >= limit:
            break
    return out


# ---------- эфиры (Kick / Twitch): громкие моменты ----------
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


# ---------- сохранение: два запуска поиска записали одно и то же ----------
def ig_refetch(ids: list[str], fetch=None, pages: int = 8) -> tuple[list[dict], list[str]]:
    """Повторная загрузка Reels, чей файл уже стёрла уборка (scout/refetch.json: {"ig_<id>": "зачем"}): свежесть не важна,
    тему уже выбрал редактор. Возвращает (кандидаты, не найденные у автора). API упал - id остаётся на следующий запуск.
    2026-12-31: vf_170 и vf_171 отклонены только потому, что исходника уже не было (всего так потеряно 9 роликов)."""
    tok, me = os.environ.get("VF_IG_TOKEN", "").strip(), os.environ.get("VF_IG_USER_ID", "").strip()
    if fetch is None:
        if not tok or not me:
            return [], []

        def fetch(u, after):
            page = f".after({after})" if after else ""
            fields = f"media.limit(50){page}{{id,media_url,permalink,timestamp,like_count,caption}}"
            q = urllib.parse.urlencode({"fields": f"business_discovery.username({u}){{{fields}}}", "access_token": tok})
            return get_json(f"{IG_API}/{me}?{q}", 60)["business_discovery"]["media"]
    by_author, found, lost = {}, [], []
    for cid in ids:
        info = load(SCOUT / cid / "info.json", {})
        if cid.startswith("ig_") and info.get("streamer"):
            by_author.setdefault(info["streamer"], {})[cid] = info
        else:
            lost.append(cid)
    for u, want in by_author.items():
        after = None
        try:
            for _ in range(pages):
                media = fetch(u, after)
                for m in media.get("data", []):
                    info = want.get(f"ig_{m['id']}")
                    if info and m.get("media_url"):
                        want.pop(f"ig_{m['id']}")
                        found.append({**{k: info[k] for k in ("id", "title", "views", "url", "posted") if k in info},
                                      "kind": "clip", "platform": "instagram", "streamer": u, "dl": m["media_url"]})
                after = media.get("paging", {}).get("cursors", {}).get("after")
                if not want or not after:
                    break
            lost += list(want)
        except Exception as e:  # noqa: BLE001
            print(f"instagram {u} (повтор): {str(e)[:200]}")
    return found, lost


def release_files() -> set[str]:
    """Имена файлов в релизе «finds»."""
    r = subprocess.run(["gh", "release", "view", RELEASE, "--json", "assets", "-q", ".assets[].name"],
                       capture_output=True, text=True, encoding="utf-8")
    return set(r.stdout.split()) if r.returncode == 0 else set()


def expire(index: dict, files: set[str]) -> int:
    """Находки «new», чей файл уже стёрла уборка (release_cleanup.py, 3 дня), -> «expired»: редактор не берёт в монтаж
    то, чего нет. Записи без файла по задумке (эфир: url + section) не трогаем. Список файлов пуст (сбой gh) - тоже."""
    n = 0
    for cid, v in index.items() if files else []:
        asset = load(SCOUT / cid / "info.json", {}).get("vf_asset")
        if v.get("status") == "new" and asset and asset not in files:
            v["status"] = "expired"
            n += 1
    return n


def merge_versions(path: str, remote: bytes, mine: bytes) -> bytes:
    """Конфликт при сохранении (другой запуск успел запушить раньше): словари JSON объединяются (этот запуск
    важнее), расшифровки эфиров - строки обеих версий по времени, остальное (кадры, info.json) - этот запуск."""
    if path.endswith(".json"):
        try:
            a, b = json.loads(remote), json.loads(mine)
        except ValueError:
            return mine
        if isinstance(a, dict) and isinstance(b, dict):
            return (json.dumps({**a, **b}, ensure_ascii=False, indent=1)).encode("utf-8")
        return mine
    if "/streams/" in path and path.endswith(".txt"):
        rows = dict.fromkeys(remote.decode("utf-8").splitlines() + mine.decode("utf-8").splitlines())
        key = lambda x: float(m.group(1)) if (m := re.match(r"\[(\d+(?:\.\d+)?)\]", x)) else 0.0  # noqa: E731
        return "".join(x + "\n" for x in sorted((r for r in rows if r.strip()), key=key)).encode("utf-8")
    return mine


def resolve_conflicts() -> int:
    """Во время git pull --rebase: каждую конфликтную запись собрать merge_versions и отметить решённой."""
    files = subprocess.run(["git", "diff", "--name-only", "--diff-filter=U"], capture_output=True, text=True).stdout.split()
    for f in files:
        show = lambda stage: subprocess.run(["git", "show", f":{stage}:{f}"], capture_output=True).stdout  # noqa: E731
        Path(f).write_bytes(merge_versions(f, show(2), show(3)))   # при rebase 2 - уже на сервере, 3 - этот запуск
        run("git", "add", f)
    return len(files)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hits", type=int, default=4, help="сколько кусков эфиров по темам (wanted.json) скачать за запуск")
    ap.add_argument("--index-min", type=float, default=60, help="сколько минут эфиров перевести в текст за запуск (Groq)")
    ap.add_argument("--wanted", type=int, default=0, help="сколько видео YouTube по теме (сервер GitHub YouTube не пускает)")
    ap.add_argument("--clips", type=int, default=2, help="сколько клипов подготовить за запуск")
    ap.add_argument("--ig", type=int, default=8, help="сколько свежих Reels-гайдов Instagram подготовить за запуск")
    ap.add_argument("--vod", type=int, default=0, help="сколько эфиров (громкие моменты) разобрать за запуск")
    ap.add_argument("--resolve", action="store_true", help="решить конфликт сохранения (scout.yml, шаг save)")
    a = ap.parse_args()
    if a.resolve:
        print(f"решено конфликтов: {resolve_conflicts()}")
        return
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
    files = release_files()
    print(f"файл стёрт уборкой: {expire(index, files)} находок -> expired")
    refetch = load(SCOUT / "refetch.json", {})
    again, lost = safe(ig_refetch, [i for i in refetch if f"{i}.mp4" not in files]) or ([], [])
    if lost:
        print("повтор: у автора больше нет:", ", ".join(lost))
    print(f"спрос: {len(safe(demand, seen))} подсказок поиска")
    pool = safe(stream_pool, src)
    print(f"эфиров GTA 6: {len(pool)}; переведено в текст {safe(index_streams, pool, a.index_min) or 0:.0f} мин")
    todo = (again + safe(topic_hits, seen, known, a.hits)
            + (safe(wanted_candidates, seen, known, a.wanted)[:a.wanted] if a.wanted else [])
            + safe(ig_candidates, src, seen, known)[:a.ig]
            + safe(clip_candidates, src, seen, known)[:a.clips] + (safe(vod_candidates, src, seen, known)[:a.vod] if a.vod else []))
    print(f"новых кандидатов: {len(todo)}")
    started = datetime.now(timezone.utc)
    for c in todo:
        if datetime.now(timezone.utc) - started > timedelta(minutes=70):
            print("время вышло - остальное в следующий запуск")
            break
        print(f"- {c['id']} {c.get('streamer')} {c.get('page') or c['url']} {c.get('topic') or ''}")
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
    if refetch:                                      # остаются только те, что не вышло докачать сейчас
        ready = files | {f"{c['id']}.mp4" for c in again if index.get(c["id"], {}).get("found") == now
                         and index[c["id"]]["status"] == "new"}
        save(SCOUT / "refetch.json", {i: w for i, w in refetch.items() if f"{i}.mp4" not in ready and i not in lost})
    save(SCOUT / "seen.json", seen)
    save(SCOUT / "index.json", index)


if __name__ == "__main__":
    main()
