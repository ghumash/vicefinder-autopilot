"""Снимок аналитики ViceFinder раз в день (сервер GitHub, analytics.yml в ghumash/vicefinder-autopilot).

Формат - общий для ежедневного отчёта (04_Система/Отчёты/_Задание.md):
analytics/данные/<ГГГГ-ММ-ДД>.json = {"date", "accounts": {"youtube": {subscriberCount, viewCount, videoCount}},
"youtube": [{id, title, published, views_public, likes, comments}], "instagram_account": {followers_count, media_count},
"instagram": [{id, url, folder, published, views, likes, comments}]} - Instagram @vicefinder с 2026-12-04 (VF_IG_TOKEN, VF_IG_USER_ID;
нет ключа или API упал - YouTube всё равно сохраняется).
Токен - VF_YT_TOKEN_FILE (секрет VF_YT_TOKEN), канал - vf_upload.CHANNEL_ID. Запуск: python vf_analytics.py
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from vf_upload import CHANNEL_ID, service


def ig_get(path: str, **params) -> dict:
    q = urllib.parse.urlencode({**params, "access_token": os.environ["VF_IG_TOKEN"].strip()})
    return json.load(urllib.request.urlopen(f"https://graph.facebook.com/v21.0/{path}?{q}", timeout=60))


def instagram() -> tuple[dict, list]:
    """@vicefinder: подписчики и цифры каждого Reels (папка ролика - по jobs/*/ig.json)."""
    user = os.environ.get("VF_IG_USER_ID", "").strip()
    if not user or not os.environ.get("VF_IG_TOKEN", "").strip():
        return {}, []
    acc = ig_get(user, fields="followers_count,media_count")
    by_id = {}
    for f in Path("jobs").glob("*/ig.json"):
        by_id[json.loads(f.read_text(encoding="utf-8")).get("id")] = f.parent.name
    items, after = [], None
    while True:
        r = ig_get(f"{user}/media", fields="id,permalink,timestamp,like_count,comments_count", limit=50,
                   **({"after": after} if after else {}))
        for m in r.get("data", []):
            try:
                views = ig_get(f"{m['id']}/insights", metric="views")["data"][0]["values"][0]["value"]
            except Exception:  # noqa: BLE001
                views = None
            items.append({"id": m["id"], "url": m["permalink"], "folder": by_id.get(m["id"]), "published": m["timestamp"],
                          "views": views, "likes": m.get("like_count", 0), "comments": m.get("comments_count", 0)})
        after = r.get("paging", {}).get("cursors", {}).get("after") if r.get("paging", {}).get("next") else None
        if not after:
            break
    return {k: acc.get(k) for k in ("followers_count", "media_count")}, items


def main():
    yt = service(interactive=False)
    ch = yt.channels().list(part="statistics,contentDetails", id=CHANNEL_ID).execute()["items"][0]
    st = ch["statistics"]
    up = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while True:
        r = yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=50, pageToken=token).execute()
        ids += [i["contentDetails"]["videoId"] for i in r["items"]]
        token = r.get("nextPageToken")
        if not token:
            break
    vids = []
    for i in range(0, len(ids), 50):
        for v in yt.videos().list(part="snippet,statistics,status", id=",".join(ids[i:i + 50])).execute()["items"]:
            s = v.get("statistics", {})
            vids.append({"id": v["id"], "title": v["snippet"]["title"],
                         "published": v["status"].get("publishAt") or v["snippet"]["publishedAt"],
                         "privacy": v["status"]["privacyStatus"], "views_public": int(s.get("viewCount", 0)),
                         "likes": int(s.get("likeCount", 0)), "comments": int(s.get("commentCount", 0))})
    try:
        ig_acc, ig_items = instagram()
    except Exception as e:  # noqa: BLE001
        print(f"instagram: {str(e)[:200]}")
        ig_acc, ig_items = {}, []
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out = Path("analytics") / "данные" / f"{day}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"date": day, "accounts": {"youtube": {k: int(st.get(k, 0)) for k in
                                                                    ("subscriberCount", "viewCount", "videoCount")}},
                               "youtube": vids, "instagram_account": ig_acc, "instagram": ig_items},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ok: {out} - подписчиков {st.get('subscriberCount')}, роликов {len(vids)}; Instagram: "
          f"{ig_acc.get('followers_count')} подписчиков, {len(ig_items)} Reels")


if __name__ == "__main__":
    main()
