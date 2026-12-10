"""Export complete context matches and daily snippet totals from YAML definitions."""
import argparse
import csv
import json
from datetime import date, timedelta
from pathlib import Path
import re
import tempfile

import yaml
from PIL import Image, ImageDraw, ImageFont

from radiotalk.client import Client
from radiotalk.common import parse_time
from radiotalk.search import SearchBackend

FIELDS = ("title", "start_date", "end_date", "query")
COLUMNS = ("id", "callsign", "state", "city", "show_name", "parent_audio_id",
           "source_object_sha256", "segment_start_time", "segment_end_time", "content")
MEMBERS = ("snippet_id", "source_line", "segment_start_time", "segment_end_time")
MEMBER_DETAILS = (*MEMBERS, "start_offset", "end_offset", "speaker_id", "speaker_scope_id", "show_name")
CONTEXT_DETAILS = ("corpus_id", "build_id", "context_policy_id", "context_policy_sha256",
                   "break_before", "break_after", "quality_flags", "incomplete_at_selection_edge")


def definition(raw):
    node = yaml.compose(raw, Loader=yaml.SafeLoader)
    if not isinstance(node, yaml.MappingNode):
        raise ValueError("Expected a mapping of four fields")
    values = {}
    for key, value in node.value:
        if (key.value not in FIELDS or key.value in values or
                value.tag != "tag:yaml.org,2002:str" or not value.value.strip()):
            raise ValueError("Use four distinct string fields and quote the dates")
        values[key.value] = value.value
    if set(values) != set(FIELDS):
        raise ValueError(f"Required fields are {', '.join(FIELDS)}")
    title = values["title"]
    if title in (".", "..") or re.search(r"[/\\\x00-\x1f]", title):
        raise ValueError("Title must be a single folder name")
    for field in ("start_date", "end_date"):
        value = values[field]
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError(f"{field} must use YYYY-MM-DD")
    if values["start_date"] >= values["end_date"]:
        raise ValueError("start_date must precede end_date")
    return values


def chart(path, days, values, label, title):
    image = Image.new("RGB", (1100, 460), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=17)
    left, right, top, bottom = 90, 1020, 80, 380
    maximum = max(max(values), 1)
    draw.text((left, 12), title, fill="black", font=font)
    draw.text((left, 40), label, fill="black", font=font)
    for tick in range(5):
        y = bottom - tick * (bottom - top) / 4
        draw.line((left, y, right, y), fill="#d8dee4")
        draw.text((left-8, y), f"{maximum*tick/4:.3g}", anchor="rm", fill="black", font=font)
    points = []
    for i, value in enumerate(values):
        x = left + (right-left)*i/max(1, len(days)-1)
        points.append((x, bottom - (bottom-top)*value/maximum))
    for i in sorted({round(t*(len(days)-1)/4) for t in range(5)}):
        draw.text((points[i][0], bottom+8), days[i], anchor="mt", fill="black", font=font)
    if len(points) > 1:
        draw.line(points, fill="#17689b", width=3)
    else:
        draw.circle(points[0], radius=3, fill="#17689b")
    draw.text((left, 430), "UTC date of snippet start", fill="black", font=font)
    image.save(path)


def export(backend, raw, spec, root):
    root.mkdir(exist_ok=True, parents=True)
    target = root / spec["title"]
    if target.exists():
        raise ValueError(f"Output already exists: {target}")
    start, end = spec["start_date"], spec["end_date"]
    dsl = backend.query_body(spec["query"], "context", start=start+"T00:00:00Z", end=end+"T00:00:00Z")
    first = date.fromisoformat(start)
    daily = {(first+timedelta(days=i)).isoformat(): [0, 0]
             for i in range((date.fromisoformat(end)-first).days)}
    fields = [*COLUMNS, *CONTEXT_DETAILS, *("members."+key for key in MEMBER_DETAILS)]
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "result"
        folder.mkdir()
        (folder/"query.yaml").write_bytes(raw)
        with (folder/"contexts.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(["index", *COLUMNS, "snippet_count", "snippet_duration_ns",
                             "snippet_ids", "source_lines", "members_json", "context_metadata_json"])
            with backend.pages("context", dsl, source_fields=fields) as pages:
                for page in pages:
                    for hit in page:
                        source = hit["_source"]
                        members = source["members"]
                        duration = 0
                        for member in members:
                            stamp = member["segment_start_time"]
                            ns = parse_time(member["segment_end_time"]) - parse_time(stamp)
                            bucket = daily[stamp[:10]]
                            bucket[0] += 1
                            bucket[1] += ns
                            duration += ns
                        writer.writerow([hit["_index"], *(source.get(k) for k in COLUMNS),
                                         len(members), duration,
                                         " ".join(m["snippet_id"] for m in members),
                                         " ".join(str(m["source_line"]) for m in members),
                                         json.dumps(members, ensure_ascii=False),
                                         json.dumps({k: source[k] for k in CONTEXT_DETAILS if k in source}, ensure_ascii=False)])
        minutes = [ns/60_000_000_000 for _, ns in daily.values()]
        counts = [count for count, _ in daily.values()]
        with (folder/"daily.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(["utc_date", "constituent_snippets", "snippet_minutes"])
            writer.writerows(zip(daily, counts, minutes))
        for filename, values, label in (("snippets.png", counts, "Snippets in matching contexts"),
                                        ("minutes.png", minutes, "Recorded snippet minutes in matching contexts")):
            chart(folder/filename, list(daily), values, label, spec["title"])
        folder.rename(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--config", type=Path, default=Path(".local/ec2/october-march.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("analysis-output"))
    args = parser.parse_args()
    backend = SearchBackend(Client.from_path(args.config))
    for path in args.files:
        raw = path.read_bytes()
        spec = definition(raw)
        print(f"Running {path} for {spec['title']}", flush=True)
        print(f"Saved {export(backend, raw, spec, args.output_dir)}", flush=True)


if __name__ == "__main__":
    main()
