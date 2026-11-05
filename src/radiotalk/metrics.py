"""Streaming exact counters over engine-produced positions, never document frequency."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from .common import parse_time

FIELDS = ("callsign", "state", "city", "show_name")


@lru_cache(maxsize=4096)
def time_bucket(timestamp, interval):
    if interval not in ("hour", "day", "week"):
        raise ValueError("Interval must be hour, day, or week")
    seconds = parse_time(timestamp) // 1_000_000_000
    date = datetime.fromtimestamp(seconds, timezone.utc).replace(minute=0, second=0, microsecond=0)
    if interval != "hour":
        date = date.replace(hour=0)
    if interval == "week":
        date -= timedelta(days=date.weekday())  # UTC Monday, matches calendar week
    return date.strftime("%Y-%m-%dT%H:%M:%SZ")


class Metrics:
    """Memory scales with distinct output buckets, never with matched documents."""
    def __init__(self, interval, unit):
        if interval not in ("hour", "day", "week"):
            raise ValueError("Invalid interval")
        self.interval, self.unit = interval, unit
        self.total = 0
        self.timeline = Counter()
        self.breakdowns = {field: Counter() for field in FIELDS}

    def add(self, source, count=1):
        self.total += count
        self.timeline[time_bucket(source["segment_start_time"], self.interval)] += count
        for field, counts in self.breakdowns.items():
            counts[source.get(field)] += count

    def result(self):
        return {"unit": self.unit, "count": self.total, "interval": self.interval, "timezone": "UTC",
                "timeline": [{"start": key, "count": value} for key, value in sorted(self.timeline.items())],
                "breakdowns": {field: [{"value": key, "count": value} for key, value in
                                       sorted(counts.items(), key=lambda item: (item[0] is not None, item[0] or ""))]
                               for field, counts in self.breakdowns.items()}}


def matching_spans(tokens, target):
    """Yield first/last engine tokens for every matching positional span, overlaps included."""
    if target["type"] == "prefix":
        for token in tokens:
            if token["term"].startswith(target["tokens"][0]):
                yield token, token
        return
    terms = target["tokens"]
    positions = {token["position"]: token for token in tokens}
    for first in tokens:
        position = first["position"]
        if all(positions.get(position + i, {}).get("term") == term for i, term in enumerate(terms)):
            yield first, positions[position + len(terms) - 1]
