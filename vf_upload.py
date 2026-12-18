"""Загрузка роликов ViceFinder на YouTube через API (свой канал, свой проект Google Cloud, свой токен).

  python vf_upload.py auth                    # вход аккаунтом канала ViceFinder (OAuth-клиент «ViceFinder robot», свой проект vicefinder-uploader; ключ ~/.config/vicefinder/client_secret.json)
  python vf_upload.py up <папка> [--at "YYYY-MM-DD HH:MM"] [--dry]   # без --at - ближайший свободный слот
  python vf_upload.py queue                   # всё из upload_queue.json (список папок по порядку) - по слотам
  python vf_upload.py thumbs                  # поставить cover_yt.jpg всем роликам из Публикации.md (после подтверждения телефона канала)
Ролик грузится private с publishAt: в это время YouTube сам открывает доступ. Обложка - cover_yt.jpg (у нового
канала без подтверждения телефона свои обложки не ставятся - тогда обложкой остаётся последний кадр ролика).
Название - "title" в explainer.json, описание - шаблон Документы/Настройки_канала.md + кредит авторов кадров
("credit" в explainer.json + стример из clip.json рядом с исходником, если есть). Итог - Документы/Публикации.md.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from vf_stock import DAY_CAP, ET, STOCK_DAYS, published_times, stock  # noqa: F401 - запас и лимит дня, общие с редактором

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHANNEL_ID = "UCx57HPsrdtz1URObrImkVGg"                       # Vice Finder (@ViceFinder), 2026-11-26
SCOPES = ["https://www.googleapis.com/auth/youtube", "https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly", "https://www.googleapis.com/auth/yt-analytics.readonly"]
SLOTS_ET = ["11:00", "14:00", "16:00", "19:00", "22:00"]
LATER_HOURS = (11, 16, 21)  # следующие дни - ровно по дню (ET)
LEAD = timedelta(hours=3)   # грузим минимум за 3 ч до выхода: YouTube успевает обработать HD (Тигран 2026-11-27)
TOKEN = Path(os.environ.get("VF_YT_TOKEN_FILE") or Path.home() / ".config" / "vicefinder" / "yt_token.json")
QUEUE = HERE / "upload_queue.json"
PUBS = Path(os.environ.get("VF_PUBLICATIONS") or ROOT / "Документы" / "Публикации.md")   # в облаке - publications.md робота
CLIPS = Path(os.environ.get("VF_CLIPS") or ROOT / "clips")
TAGS = ["GTA 6", "GTA VI", "GTA 6 guide", "GTA 6 tips", "GTA 6 how to", "GTA 6 secrets", "GTA 6 locations",
        "Grand Theft Auto 6", "ViceFinder"]
LINKS = {"twitch": "twitch.tv/{}", "kick": "kick.com/{}"}


def client_secret() -> str:
    p = os.environ.get("VF_CLIENT_SECRET") or str(Path.home() / ".config" / "vicefinder" / "client_secret.json")
    if not Path(p).exists():
        sys.exit(f"нет ключа OAuth {p} (проект Google Cloud vicefinder-uploader)")
    return p


def service(interactive: bool = True):
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and not creds.valid and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        if not interactive:
            sys.exit("нет входа - python vf_upload.py auth")
        from google_auth_oauthlib.flow import InstalledAppFlow
        creds = InstalledAppFlow.from_client_secrets_file(client_secret(), SCOPES).run_local_server(
            port=0, prompt="consent", open_browser=not os.environ.get("VF_NO_BROWSER"))
        TOKEN.parent.mkdir(parents=True, exist_ok=True)
        TOKEN.write_text(creds.to_json(), encoding="utf-8")
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    me = yt.channels().list(part="id,snippet", mine=True).execute().get("items", [])
    if not me or me[0]["id"] != CHANNEL_ID:
        sys.exit(f"вошли не в тот канал: {me and me[0]['snippet']['title']} - нужен Vice Finder ({CHANNEL_ID})")
    return yt


def channel_videos(yt) -> list:
    """Все ролики канала (snippet + status), любой статус."""
    up = yt.channels().list(part="contentDetails", id=CHANNEL_ID).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while True:
        r = yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=50, pageToken=token).execute()
        ids += [i["contentDetails"]["videoId"] for i in r["items"]]
        token = r.get("nextPageToken")
        if not token:
            break
    return [v for i in range(0, len(ids), 50)
            for v in yt.videos().list(part="snippet,status", id=",".join(ids[i:i + 50])).execute()["items"]]


def scheduled(yt) -> list:
    return [datetime.fromisoformat(v["status"]["publishAt"].replace("Z", "+00:00"))
            for v in channel_videos(yt) if v["status"].get("publishAt")]


def on_channel(yt, title: str) -> dict | None:
    """Ролик с таким же названием уже есть на канале (любой статус) - второй раз не загружаем (Тигран 2026-11-26)."""
    return next((v for v in channel_videos(yt) if v["snippet"]["title"].strip().lower() == title.strip().lower()), None)


def with_local(taken: list, jobs: Path = Path(__file__).resolve().parent / "jobs") -> list:
    """Слоты из YouTube + из jobs/*/published.json. YouTube отдаёт publishAt только что загруженного ролика не сразу:
    2026-12-16 publish.yml грузил 3 ролика подряд (каждый - отдельный запуск vf_upload.py), все трое увидели слот
    свободным - вышли в одну минуту, а 17 декабря стало 6 роликов при лимите 3."""
    return taken + [t for t in published_times(jobs) if not any(abs((t - x).total_seconds()) < 60 for x in taken)]


def free_slot(taken: list, after: datetime) -> datetime:
    day = after.astimezone(ET).date()
    for d in range(60):
        for s in SLOTS_ET:
            h, m = map(int, s.split(":"))
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=ET) + timedelta(days=d)
            if t > after and not any(abs((t - x).total_seconds()) < 600 for x in taken):
                return t
    sys.exit("нет свободного слота на 60 дней")


def fast_slot(taken: list, now: datetime | None = None) -> datetime:
    """Свежая тема - как можно раньше (правило Тиграна 2026-11-25), но не больше DAY_CAP в день (2026-12-04):
    сегодня - ближайший целый час 9-23 ET через LEAD+, свободный ±25 мин; день полон - следующий день в LATER_HOURS."""
    now = now or datetime.now(timezone.utc)
    t = (now + LEAD).astimezone(ET).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    today = now.astimezone(ET).date()
    per_day = lambda d: sum(1 for x in taken if x.astimezone(ET).date() == d)
    for _ in range(24 * 60):
        d = t.date()
        if (9 <= t.hour <= 23 and per_day(d) < DAY_CAP and (d == today or t.hour in LATER_HOURS)
                and not any(abs((t - x).total_seconds()) < 1500 for x in taken)):
            return t
        t += timedelta(hours=1)
    return free_slot(taken, now + LEAD)


def credits(cfg: dict, folder: Path) -> list[str]:
    """Кредит авторов кадров: "credit" из explainer.json + стример из clip.json рядом с исходником (если есть)."""
    out = [cfg["credit"]] if cfg.get("credit") else []
    for s in cfg.get("shots", []):
        cj = (folder / s["src"]).parent / "clip.json" if "src" in s else None
        if not cj or not cj.exists():
            continue
        c = json.loads(cj.read_text(encoding="utf-8"))
        name, plat = c.get("streamer"), c.get("platform", "twitch")
        link = c.get("source_url") if plat in ("youtube", "instagram") else LINKS.get(plat, "{}").format((name or "").lower().replace(" ", ""))
        line = f"Gameplay: {name} - {link}"
        if name and line not in out:
            out.append(line)
    return out


def meta(folder: Path) -> dict:
    cfg = json.loads((folder / "explainer.json").read_text(encoding="utf-8"))
    first = cfg["script"].split(". ")[0].rstrip(".") + "."
    desc = "\n".join([first, "", *credits(cfg, folder), "", "ViceFinder - quick GTA 6 guides. New Shorts every day, subscribe!",
                      "", "#GTA6 #GTAVI #GTA6Guide #GTA6Tips #Shorts"])
    title = cfg.get("title") or cfg["hook"].replace("*", "")
    return {"title": title[:100], "description": desc, "tags": TAGS}


def upload(yt, folder: Path, at: datetime, dry: bool) -> str:
    body = {"snippet": {**meta(folder), "categoryId": "20", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": {"privacyStatus": "private", "publishAt": at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False, "embeddable": True}}
    print(json.dumps({"file": str(folder / "clip.mp4"), **body}, ensure_ascii=False, indent=1))
    if dry:
        return ""
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(folder / "clip.mp4"), chunksize=8 << 20, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    if not os.environ.get("VF_THUMB_LATER"):  # облако ставит обложку позже (`thumb`): сразу после загрузки YouTube её теряет
        cover = folder / "cover_yt.jpg"
        if cover.exists():
            try:
                set_thumb(yt, resp["id"], cover)
            except Exception as e:  # noqa: BLE001
                print(f"  обложка не поставлена: {str(e)[:160]}")
    log(folder, resp["id"], at)
    return resp["id"]


def set_thumb(yt, vid: str, cover: Path):
    yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(cover), mimetype="image/jpeg")).execute()


def log(folder: Path, vid: str, at: datetime):
    p = PUBS
    if not p.exists():
        p.write_text("# Публикации ViceFinder\n\nПишет `pipeline/vf_upload.py`. Время - ET (Нью-Йорк).\n\n"
                     "| Папка | Название | Выход (ET) | YouTube |\n|---|---|---|---|\n", encoding="utf-8")
    title = meta(folder)["title"]
    with p.open("a", encoding="utf-8") as f:
        f.write(f"| {folder.name} | {title} | {at.astimezone(ET):%Y-%m-%d %H:%M} | youtube.com/shorts/{vid} |\n")


def thumbs(yt):
    import re
    rows = PUBS.read_text(encoding="utf-8").splitlines()
    for r in rows:
        m = re.match(r"\| (\S+) \|.*youtube.com/shorts/([\w-]+)", r)
        if not m or not (CLIPS / m[1] / "cover_yt.jpg").exists():
            continue
        try:
            yt.thumbnails().set(videoId=m[2], media_body=MediaFileUpload(str(CLIPS / m[1] / "cover_yt.jpg"),
                                                                         mimetype="image/jpeg")).execute()
            print(f"ok: обложка {m[1]}")
        except Exception as e:  # noqa: BLE001
            print(f"нет: {m[1]} - {str(e)[:120]}")


def cli_args(argv: list[str]) -> list[str]:
    """id ролика YouTube может начинаться с «-» (-vHZu6l6e3s, 2026-12-05): argparse принимает его за ключ,
    обложка не ставилась 6+ ч. Такой id (11 знаков, не наш ключ) уходит после «--» - как обычный аргумент."""
    out, tail = [], []
    for x in argv:
        (tail if len(x) == 11 and x.startswith("-") and not x.startswith("--") else out).append(x)
    return out + (["--", *tail] if tail else [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["auth", "up", "queue", "thumbs", "thumb", "stock"])
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--at")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--file", help="thumb: файл обложки (folder = id ролика)")
    ap.add_argument("--fast", action="store_true", help="ближайший свободный час 9-23 ET, а не сетка 5 слотов")
    a = ap.parse_args(cli_args(sys.argv[1:]))
    yt = service(interactive=a.cmd == "auth")
    if a.cmd == "auth":
        print("ok: вход в Vice Finder")
        return
    if a.cmd == "thumbs":
        return thumbs(yt)
    if a.cmd == "thumb":  # облако: обложка ролику через 20+ мин после загрузки; ошибка - код 1, повтор в следующий запуск
        set_thumb(yt, a.folder, Path(a.file))
        return print(f"ok: обложка {a.folder}")
    taken = [] if a.dry else with_local(scheduled(yt))
    if a.cmd == "stock":    # облако: health/stock.json - редактор не делает новое, когда запас полон
        st = stock(taken)
        Path(a.folder or "health/stock.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        return print(f"запас: {st['ahead']} роликов, {st['days']} дн., до {st['last']}")
    after = datetime.now(timezone.utc) + LEAD
    folders = [Path(a.folder)] if a.cmd == "up" else [CLIPS / f for f in json.loads(QUEUE.read_text(encoding="utf-8"))]
    for f in folders:
        at = (datetime.strptime(a.at, "%Y-%m-%d %H:%M").replace(tzinfo=ET) if a.at
              else fast_slot(taken) if a.fast else free_slot(taken, after))
        dup = None if a.dry else on_channel(yt, meta(f.resolve())["title"])
        if dup:
            pa = dup["status"].get("publishAt")
            when = datetime.fromisoformat(pa.replace("Z", "+00:00")).astimezone(ET).strftime("%Y-%m-%d %H:%M") if pa else "-"
            print(f"ok: {f.name} -> youtube.com/shorts/{dup['id']} уже на канале ({dup['status']['privacyStatus']}), "
                  f"повторно не загружаю, в {when} ET")
            continue
        try:
            vid = upload(yt, f.resolve(), at, a.dry)
        except Exception as e:  # noqa: BLE001
            if "uploadLimitExceeded" in str(e):
                print("лимит загрузок YouTube на сутки - остальное завтра")
                sys.exit(3)
            raise
        taken.append(at)
        print(f"ok: {f.name} -> youtube.com/shorts/{vid} в {at.astimezone(ET):%Y-%m-%d %H:%M} ET")
        if a.cmd == "queue" and not a.dry:
            q = [x for x in json.loads(QUEUE.read_text(encoding="utf-8")) if x != f.name]
            QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
