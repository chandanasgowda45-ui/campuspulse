"""Timetable engine: is the class over, and is another one about to start?"""
from datetime import datetime, timedelta
import pandas as pd


def _to_dt(hhmm: str, today: datetime) -> datetime:
    h, m = map(int, hhmm.strip().split(":"))
    return today.replace(hour=h, minute=m, second=0, microsecond=0)


def class_state(room, now, csv_path, next_window_min=15):
    """Return (class_finished, next_class_soon, last_end_dt_or_None)."""
    df = pd.read_csv(csv_path, dtype=str)
    rows = df[df["classroom"].str.strip() == str(room)]
    if rows.empty:
        return False, False, None  # unknown room: never raise an alert

    starts = [_to_dt(s, now) for s in rows["start_time"]]
    ends = [_to_dt(e, now) for e in rows["end_time"]]

    in_progress = any(s <= now < e for s, e in zip(starts, ends))
    past_ends = [e for e in ends if e <= now]
    soon = any(
        now <= s <= now + timedelta(minutes=next_window_min) for s in starts
    )

    class_finished = (not in_progress) and bool(past_ends)
    last_end = max(past_ends) if past_ends else None
    return class_finished, soon, last_end


if __name__ == "__main__":
    print(class_state("301", datetime.now(), "timetable.csv"))
