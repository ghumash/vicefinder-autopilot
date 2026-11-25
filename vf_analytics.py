"""Снимок аналитики ViceFinder раз в день (сервер GitHub, analytics.yml в ghumash/vicefinder-autopilot).

Формат - как у Live From Vice, чтобы ежедневный отчёт (04_Система/Отчёты/_Задание.md) читал оба канала одинаково:
analytics/данные/<ГГГГ-ММ-ДД>.json = {"date", "accounts": {"youtube": {subscriberCount, viewCount, videoCount}},
"youtube": [{id, title, published, views_public, likes, comments}], "instagram": [] (позже)}.
Токен - VF_YT_TOKEN_FILE (секрет VF_YT_TOKEN), канал - vf_upload.CHANNEL_ID. Запуск: python vf_analytics.py
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from vf_upload import CHANNEL_ID, service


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
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out = Path("analytics") / "данные" / f"{day}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"date": day, "accounts": {"youtube": {k: int(st.get(k, 0)) for k in
                                                                    ("subscriberCount", "viewCount", "videoCount")}},
                               "youtube": vids, "instagram": []}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ok: {out} - подписчиков {st.get('subscriberCount')}, роликов {len(vids)}")


if __name__ == "__main__":
    main()
