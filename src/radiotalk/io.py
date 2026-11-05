"""Streaming JSONL without modifying original fields."""
import gzip
import json
import math
from datetime import datetime, timezone
from pathlib import Path


def timestamp(value):
    """Normalize epoch seconds or timezone-aware ISO 8601 to UTC epoch seconds."""
    if isinstance(value, bool):
        raise ValueError("Boolean is not a timestamp")
    if isinstance(value, (int, float)):
        result = float(value)
    elif isinstance(value, str):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError("ISO timestamp must include a timezone")
        result = dt.timestamp()
    else:
        raise ValueError("Expected epoch seconds or timezone-aware ISO timestamp")
    if not math.isfinite(result):
        raise ValueError("Timestamp must be finite")
    datetime.fromtimestamp(result, timezone.utc)  # reject unsupported ranges
    return result


def utc_iso(value):
    return datetime.fromtimestamp(timestamp(value), timezone.utc).isoformat()


def iter_records(path, *, on_error=None):
    """Yield (1-based source line, object). Fail by default; callback can audit skips.

    UTF-8 decoding errors and corrupt/truncated gzip streams always fail.
    Blank lines and non-object JSON are malformed records, not silently ignored.
    """
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            try:
                record = json.loads(line, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
                if not isinstance(record, dict):
                    raise ValueError("JSON record must be an object")
            except (ValueError, json.JSONDecodeError) as exc:
                message = f"{path}:{line_no}: {exc}"
                if on_error is None:
                    raise ValueError(message) from exc
                on_error(line_no, message)
                continue
            yield line_no, record
