import json
from radiotalk_processing.scripts.analyze import analyze, distribution


def test_percentiles():
    assert distribution(list(range(1, 101)))["p95"] == 95


def test_quality_metrics(tmp_path):
    p = tmp_path / "sample.jsonl"
    r = {"content":"hi", "signature":"same", "segment_start_time":1541001600.,
         "segment_end_time":1541001601., "callsign":"TEST", "speaker_id":"S0",
         "audio_chunk_id":"2018-10-31/TEST/16_00_00/0", "show_name":None}
    p.write_text(json.dumps(r)+"\n"+json.dumps(r)+"\n{broken\n")
    result = analyze(p)
    assert result["records"] == 2
    assert result["issues"]["duplicate_complete_records_excess"] == 1
    assert result["issues"]["duplicate_signature_excess_records"] == 1
    assert result["issues"]["malformed_json_lines"] == 1
    assert result["schema"]["show_name"]["null_pct"] == 100
    assert result["issues"]["same_chunk_negative_gap"] == 1


def test_invalid_timestamps_reported(tmp_path):
    p = tmp_path / "invalid.jsonl"
    p.write_text('{"content":"x", "segment_start_time":null}\n')
    result = analyze(p)
    assert result["issues"]["invalid_timestamp_records"] == 1
    assert result["earliest_start_utc"] is None
