import json
from radiotalk_processing.scripts.inspect_context import inspect


def test_parent_adjacency_and_optional_fields(tmp_path):
    p = tmp_path / "sample.jsonl"
    records = []
    for i in range(2):
        records.append({"audio_chunk_id":f"2018-10-31/TEST/16_00_00/{i}",
                        "speaker_id": "S0", "callsign": "TEST", "content":"a",
                        "segment_start_time":1541001600.0+i,
                        "segment_end_time":1541001601.0+i})
    p.write_text("".join(json.dumps(r)+"\n" for r in records))
    result = inspect(p)
    assert result["unique_parents"] == 1
    assert result["issues"]["same_parent_adjacent_pairs"] == 1
    assert result["issues"]["same_parent_zero_gap"] == 1
    assert result["issues"]["parents_multiple_show_values_including_null"] == 0
