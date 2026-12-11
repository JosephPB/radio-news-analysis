"""Empirical identifier relationships, not a context-window construction algorithm."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from radiotalk.io import iter_records
from radiotalk_processing.scripts.analyze import distribution


def inspect(source, max_records=250000):
    parents = defaultdict(lambda: {"n":0, "callsigns":set(), "shows":set(), "speakers":set(),
                                   "start":float("inf"), "end":float("-inf"), "suffixes":set()})
    issues = Counter()
    speaker_parents = defaultdict(set)
    closed = set()
    same_parent_gaps, same_station_gaps = [], []
    parent_examples, regressions = [], []
    prev = None
    signature_content = defaultdict(set)
    n = 0
    def meta(r):
        return {k:r.get(k) for k in ("audio_chunk_id", "speaker_id", "callsign", "show_name", "segment_start_time", "segment_end_time")}
    for number, r in iter_records(source):
        n += 1
        if n > max_records:
            raise ValueError("Use a bounded sample")
        parent, suffix = r["audio_chunk_id"].rsplit("/", 1)
        p = parents[parent]
        p["n"] += 1
        p["callsigns"].add(r["callsign"])
        p["shows"].add(r.get("show_name"))
        p["speakers"].add(r["speaker_id"])
        p["suffixes"].add(int(suffix))
        p["start"] = min(p["start"], r["segment_start_time"])
        p["end"] = max(p["end"], r["segment_end_time"])
        speaker_parents[r["speaker_id"]].add(parent)
        if r.get("signature") is not None:
            signature_content[r["signature"]].add(r["content"])
        if prev:
            before, previous_parent, previous_suffix = prev
            gap = r["segment_start_time"] - before["segment_end_time"]
            regression = r["segment_start_time"] < before["segment_start_time"]
            if before["callsign"] == r["callsign"]:
                same_station_gaps.append(gap)
                issues["same_station_start_regressions"] += regression
            if parent == previous_parent:
                same_parent_gaps.append(gap)
                issues["same_parent_adjacent_pairs"] += 1
                issues["same_parent_start_regressions"] += regression
                issues["same_parent_suffix_not_increment_one"] += int(suffix) != previous_suffix + 1
                issues["same_parent_negative_gap"] += gap < -1e-6
                issues["same_parent_zero_gap"] += abs(gap) <= 1e-6
                issues["same_parent_positive_gap"] += gap > 1e-6
                if len(parent_examples) < 3:
                    parent_examples.append({"source_sample_lines":[number-1,number], "before":meta(before), "after":meta(r), "gap_seconds":gap})
            else:
                closed.add(previous_parent)
                issues["parent_reentry"] += parent in closed
            if regression and len(regressions) < 3:
                regressions.append({"source_sample_lines":[number-1,number], "before":meta(before), "after":meta(r), "same_parent":parent==previous_parent})
        prev = r,parent,int(suffix)
    issues["parents_multiple_callsigns"] = sum(len(p["callsigns"])>1 for p in parents.values())
    issues["parents_multiple_show_values_including_null"] = sum(len(p["shows"])>1 for p in parents.values())
    issues["parents_multiple_speakers"] = sum(len(p["speakers"])>1 for p in parents.values())
    issues["speaker_labels_in_multiple_parents"] = sum(len(p)>1 for p in speaker_parents.values())
    issues["signature_values_with_distinct_text"] = sum(len(v)>1 for v in signature_content.values())
    return {"records":n, "candidate_parent_definition":"audio_chunk_id.rsplit('/',1)[0]; empirical grouping only, not a validated broadcast identity",
            "unique_parents":len(parents), "issues":dict(issues),
            "records_per_parent":distribution([p["n"] for p in parents.values()]),
            "parent_span_seconds":distribution([p["end"]-p["start"] for p in parents.values()]),
            "same_parent_adjacent_gap_seconds":distribution(same_parent_gaps),
            "same_station_adjacent_gap_seconds":distribution(same_station_gaps),
            "parent_examples":parent_examples,"regression_examples":regressions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = inspect(args.input)
    args.output.write_text(json.dumps(result, indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if not k.endswith("examples")}, indent=2))


if __name__ == "__main__":
    main()
