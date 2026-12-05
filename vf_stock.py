"""Запас ViceFinder: сколько роликов ещё не вышло на YouTube и на сколько дней хватит.

Считается в момент вызова по jobs/*/published.json (время выхода «в ГГГГ-ММ-ДД ЧЧ:ММ ET») + одобренные, но ещё не
загруженные. Без ключей и библиотек Google - запускает и облачный редактор, и Доктор. health/stock.json пишет
publish.yml раз в час, но GitHub пропускает запуски по расписанию: 2026-12-04 23:51 редактор видел «запас 7» из файла,
а в расписании был 1 ролик, и новых не сделал.

    python -X utf8 vf_stock.py [папка репозитория]      # печатает JSON и обновляет health/stock.json
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
DAY_CAP = 3                 # не больше 3 роликов в день: запас на 2-3 дня, а не всё в один день (Тигран 2026-12-04)
STOCK_DAYS = 2              # расписание на 2+ дня вперёд (итого 2-3 дня) - редактор новые ролики не делает


def stock(taken: list, now: datetime | None = None, waiting: int = 0) -> dict:
    """Запас: сколько роликов ещё не вышло и на сколько дней их хватит (для редактора и Доктора)."""
    now = now or datetime.now(timezone.utc)
    ahead = sorted(x for x in taken if x > now)
    days = round((ahead[-1] - now).total_seconds() / 86400, 1) if ahead else 0.0
    return {"at": now.isoformat(timespec="seconds"), "ahead": len(ahead), "days": days,
            "last": ahead[-1].astimezone(ET).strftime("%Y-%m-%d %H:%M ET") if ahead else None,
            "full": days >= STOCK_DAYS, "day_cap": DAY_CAP, "waiting": waiting}


def published_times(jobs: Path) -> list[datetime]:
    out = []
    for p in sorted(jobs.glob("*/published.json")):
        try:
            m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d) ET", json.loads(p.read_text(encoding="utf-8")).get("at", ""))
        except (OSError, ValueError):
            continue
        if m:
            out.append(datetime.strptime(m[1], "%Y-%m-%d %H:%M").replace(tzinfo=ET))
    return out


def fresh(root: Path, now: datetime | None = None) -> dict:
    jobs = root / "jobs"
    waiting = sum(1 for a in jobs.glob("*/approved.txt") if not (a.parent / "published.json").exists())
    return stock(published_times(jobs), now, waiting)


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    st = fresh(root)
    (root / "health").mkdir(exist_ok=True)
    (root / "health" / "stock.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(st, ensure_ascii=False))
