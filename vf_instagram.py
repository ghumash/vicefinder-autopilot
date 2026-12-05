"""Выкладка роликов ViceFinder в Instagram Reels @vicefinder (облако: instagram.yml в ghumash/vicefinder-autopilot).

Свой ключ и аккаунт (Тигран 2026-11-28: проекты не смешиваются): приложение Meta «ViceFinder Publisher», системный
пользователь «VF Publisher Bot» - секреты VF_IG_TOKEN и VF_IG_USER_ID (см. Доступы.md).

Что выходит: каждый ролик, который уже вышел на YouTube (jobs/<папка>/published.json и его время прошло), один раз.
Порядок (Тигран 2026-12-05: «догнать YouTube, чтобы выходили вместе»): от старых к новым - сначала всё, что вышло
на YouTube раньше, потом вчерашнее и сегодняшнее; когда догнали - каждый новый ролик идёт сразу после YouTube.
Темп: не больше DAY_CAP в сутки, между постами не меньше GAP, только 9-23 ET. Один пост за запуск (запуск - каждый час).
GitHub часто пропускает запуски: если по темпу отстали больше чем на пост, пауза CATCH_GAP (30 мин) - догоняем.
Видео и обложка - из релиза «clips» (<папка>.mp4, <папка>_cover.jpg); файл грузится напрямую (resumable upload),
обложка - cover_url на файл релиза. Итог - jobs/<папка>/ig.json.

  python -X utf8 vf_instagram.py post [--dry]     # из корня репозитория (GH_TOKEN, VF_IG_TOKEN, VF_IG_USER_ID)
  python -X utf8 vf_instagram.py plan             # что и в каком порядке выйдет (без публикации)
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
API = "https://graph.facebook.com/v21.0"
REPO = "ghumash/vicefinder-autopilot"
RELEASE = "clips"
JOBS = Path(os.environ.get("VF_JOBS") or "jobs")
WORK = Path("work") / "ig"
DAY_CAP = 10                     # постов за 24 ч (Тигран 2026-12-05: до 10 в день, догнать YouTube; лимит API - 50)
GAP = timedelta(minutes=80)      # между постами: 10 постов в окне 9-23 ET
CATCH_GAP = timedelta(minutes=30)  # отстали от темпа (GitHub пропускает запуски по расписанию: 2026-12-05 2 из 48) - чаще
HOURS = range(9, 24)             # ET
HASHTAGS = "#GTA6 #GTAVI #GTA6Guide #GTA6Tips #GTA6Secrets #gaming"


def yt_time(pub: dict) -> datetime | None:
    """published.json: {"at": "в 2026-12-04 13:00 ET"} -> время выхода на YouTube."""
    m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", pub.get("at") or "")
    return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=ET) if m else None


def load_jobs(jobs: Path = JOBS) -> list[dict]:
    out = []
    for d in sorted(p for p in jobs.iterdir() if p.is_dir()) if jobs.exists() else []:
        pj = d / "published.json"
        if not pj.exists():
            continue
        pub = json.loads(pj.read_text(encoding="utf-8"))
        ig = d / "ig.json"
        out.append({"name": d.name, "dir": d, "yt_at": yt_time(pub), "youtube": pub.get("youtube"),
                    "ig": json.loads(ig.read_text(encoding="utf-8")) if ig.exists() else None})
    return out


def order(jobs: list[dict], now: datetime) -> list[dict]:
    """Очередь Instagram: от старых к новым (догоняем YouTube). Только уже вышедшие на YouTube."""
    todo = [j for j in jobs if not j["ig"] and j["yt_at"] and j["yt_at"] <= now]
    return sorted(todo, key=lambda j: j["yt_at"])


def can_post(posted: list[datetime], now: datetime) -> tuple[bool, str]:
    if now.astimezone(ET).hour not in HOURS:
        return False, "ночь по ET"
    day = [t for t in posted if now - t < timedelta(hours=24)]
    if len(day) >= DAY_CAP:
        return False, f"за сутки уже {len(day)} (лимит {DAY_CAP})"
    et = now.astimezone(ET)
    start = et.replace(hour=HOURS.start, minute=0, second=0, microsecond=0)
    due = min(DAY_CAP, int((et - start) / GAP) + 1)          # сколько постов уже должно быть сегодня по темпу
    today = [t for t in posted if t.astimezone(ET) >= start]
    gap = CATCH_GAP if len(today) < due - 1 else GAP           # отстали больше чем на пост - догоняем
    if posted and now - max(posted) < gap:
        return False, f"последний пост {max(posted):%H:%M} UTC, ждём {gap}"
    return True, "ok"


def next_wait(posted: list[datetime], now: datetime) -> int:
    """Через сколько секунд можно выложить следующий (по can_post, шаг 1 мин). Нужен запуску-сторожу в instagram.yml:
    расписание GitHub пропускает запуски (2026-12-05 2 из 48), поэтому запуск сам ждёт следующего поста."""
    for m in range(0, 24 * 60 + 1):
        if can_post(posted, now + timedelta(minutes=m))[0]:
            return m * 60
    return 24 * 3600


def caption(folder: Path) -> str:
    cfg = json.loads((folder / "explainer.json").read_text(encoding="utf-8"))
    title = (cfg.get("title") or cfg["hook"]).replace("*", "").strip()
    first = cfg["script"].split(". ")[0].rstrip(".") + "."
    lines = [title, "", first]
    if cfg.get("credit"):
        lines += ["", cfg["credit"]]
    lines += ["", "ViceFinder - GTA 6 guides in 30 seconds. Follow for a new guide every day!", "", HASHTAGS]
    return "\n".join(lines)[:2200]


def call(method: str, path: str, token: str, **params) -> dict:
    data = urllib.parse.urlencode({**params, "access_token": token}).encode()
    url = f"{API}/{path}" if method == "POST" else f"{API}/{path}?{data.decode()}"
    req = urllib.request.Request(url, data=data if method == "POST" else None, method=method)
    try:
        return json.load(urllib.request.urlopen(req, timeout=120))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path}: {e.read().decode(errors='replace')[:400]}") from None


def publish(job: dict, token: str, user: str) -> dict:
    """Ролик -> контейнер REELS (resumable upload файла) -> ждём FINISHED -> media_publish."""
    WORK.mkdir(parents=True, exist_ok=True)
    video = WORK / f"{job['name']}.mp4"
    subprocess.run(["gh", "release", "download", RELEASE, "-R", REPO, "-p", video.name, "-O", str(video), "--clobber"],
                   check=True)
    cover = f"https://github.com/{REPO}/releases/download/{RELEASE}/{job['name']}_cover.jpg"
    c = call("POST", f"{user}/media", token, media_type="REELS", upload_type="resumable", caption=caption(job["dir"]),
             share_to_feed="true", cover_url=cover)
    size = video.stat().st_size
    req = urllib.request.Request(c["uri"], data=video.read_bytes(), method="POST",
                                 headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)})
    up = json.load(urllib.request.urlopen(req, timeout=600))
    if not up.get("success"):
        raise RuntimeError(f"загрузка файла: {up}")
    for _ in range(60):                           # Instagram обрабатывает видео 30 с - 5 мин
        st = call("GET", c["id"], token, fields="status_code,status")
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram не принял видео: {st.get('status')}")
        time.sleep(10)
    else:
        raise RuntimeError("Instagram не обработал видео за 10 мин - повтор в следующий запуск")
    mid = call("POST", f"{user}/media_publish", token, creation_id=c["id"])["id"]
    link = call("GET", mid, token, fields="permalink").get("permalink")
    video.unlink(missing_ok=True)
    return {"id": mid, "permalink": link, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "youtube": job["youtube"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["post", "plan", "wait"])
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    now = datetime.now(timezone.utc)
    jobs = load_jobs()
    q = order(jobs, now)
    posted = [datetime.fromisoformat(j["ig"]["at"]) for j in jobs if j["ig"]]
    if a.cmd == "plan":
        print(f"в Instagram уже: {len(posted)}; в очереди: {len(q)} (~{-(-len(q) // DAY_CAP)} дн. по {DAY_CAP} в день)")
        for j in q:
            print(f"- {j['name']} (YouTube {j['yt_at']:%Y-%m-%d %H:%M} ET)")
        return
    if a.cmd == "wait":                       # для сторожа: секунды до следующего поста, -1 - очередь пуста
        return print(next_wait(posted, now) if q else -1)
    if not q:
        return print("instagram: очередь пуста")
    ok, why = can_post(posted, now)
    if not ok:
        return print(f"instagram: не сейчас - {why}; в очереди {len(q)}")
    job = q[0]
    if a.dry:
        return print(f"instagram (dry): {job['name']}\n{caption(job['dir'])}")
    token, user = os.environ.get("VF_IG_TOKEN", "").strip(), os.environ.get("VF_IG_USER_ID", "").strip()
    if not token or not user:
        sys.exit("нет VF_IG_TOKEN / VF_IG_USER_ID")
    res = publish(job, token, user)
    (job["dir"] / "ig.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ok: {job['name']} -> {res['permalink']}; в очереди ещё {len(q) - 1}")


if __name__ == "__main__":
    main()
