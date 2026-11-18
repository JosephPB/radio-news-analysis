"""Canonical identity, exact source-time conversion, and bounded serialization."""
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def identity(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def epoch_ns(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Invalid timestamp")
    try:
        value = Decimal(str(value)) * 1_000_000_000
        if not value.is_finite() or value != value.to_integral_value():
            raise ValueError("Timestamp must be finite and exactly representable in nanoseconds")
        value = int(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid timestamp") from exc
    if not 0 <= value <= 9223372036854775807:
        raise ValueError("Timestamp outside date_nanos range")
    return value


def iso_ns(value):
    seconds, nanos = divmod(value, 1_000_000_000)
    dt = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{nanos:09d}Z"


def utf16_length(text):
    return len(text.encode("utf-16-le")) // 2


def load_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def parse_time(value):
    """Timezone-aware ISO input to integer nanoseconds, without float rounding."""
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})", value)
    if not match or (match[3] != "Z" and
                     (int(match[3][1:3]) > 23 or int(match[3][4:6]) > 59)):
        raise ValueError("Expected timezone-aware ISO timestamp with at most nine fractional digits")
    base = datetime.fromisoformat(match[1] + match[3].replace("Z", "+00:00"))
    delta = base.astimezone(timezone.utc)-datetime(1970,1,1,tzinfo=timezone.utc)
    return epoch_ns(Decimal(delta.days*86400+delta.seconds) + Decimal("0."+(match[2] or "0")))
