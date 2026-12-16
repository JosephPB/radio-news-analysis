# RadioTalk Phase 1 data notes

Observed on 2026-11-05. This is an empirical Phase 1 record, not a search architecture. All quality/context rates below describe the **224,669-record development sample** unless explicitly stated otherwise. Other months were not content-inspected.

## Official source

- [MIT RadioTalk repository](https://github.com/mit-ccc/RadioTalk) documents the JSONL release and field meanings.
- Release: `s3://radio-talk/v1.0/`; [public HTTPS S3 inventory](https://radio-talk.s3.amazonaws.com/?list-type=2&prefix=v1.0/).
- The listing returned 12 objects with `IsTruncated=false`. No separate manifest object was listed. The saved [XML listing](source_listing.xml) and [release probe](release_probe.json) retain keys, sizes, modification dates, ETags, and observed prefix schemas.
- `v1.0` is the release prefix. No per-record schema version was observed. Monthly filenames use unpadded months (`2018_9`, `2019_1`), not consistently `YYYY_MM`.
- Unexpectedly, the official listing includes September 2018. Its exact temporal coverage was not inspected. This project retains October–March as the intended research period.
- Anonymous HTTPS HEAD/GET/Range works. No AWS credentials, boto3, or AWS CLI are required. Initial sandbox DNS access failed; approved network access succeeded. The initial system-Python editable install failed due to old pip; the resolved environment uses bundled Python 3.12.14 and pinned dependencies. No unresolved acquisition/setup failure remains.

## Files inspected

Byte counts are exact S3 object sizes. Periods for uninspected monthly objects are filename labels only, not validated timestamp coverage. Sizes are compressed for `.gz`/`.tgz`; other object sizes are raw.

| Object under `v1.0/` | Period | Bytes | Inspection |
|---|---|---:|---|
| `models/radiotalk_kaldi_model_20191106.tgz` | Release / auxiliary | 1,913,606,859 | Listing only |
| `monthly/2018_10.json.gz` | 2018-10 | 1,569,145,129 | Complete one-file download; streamed all 19,780,229 records; detailed sample audit |
| `monthly/2018_11.json.gz` | 2018-11 | 1,546,700,760 | Listing only |
| `monthly/2018_12.json.gz` | 2018-12 | 1,636,294,163 | Listing only |
| `monthly/2018_9.json.gz` | 2018-9 | 7,815,895 | Listing only |
| `monthly/2019_1.json.gz` | 2019-1 | 1,704,759,342 | Listing only |
| `monthly/2019_2.json.gz` | 2019-2 | 1,547,845,112 | Listing only |
| `monthly/2019_3.json.gz` | 2019-3 | 1,669,349,284 | Listing only |
| `radiotalk.json.gz` | Release / auxiliary | 9,893,499,993 | Only 262,144-byte compressed prefix; 2,909 complete JSONL records |
| `word2vec/radiotalk.model` | Release / auxiliary | 3,480,035 | Listing only |
| `word2vec/radiotalk.model.trainables.syn1neg.npy` | Release / auxiliary | 64,761,728 | Listing only |
| `word2vec/radiotalk.model.wv.vectors.npy` | Release / auxiliary | 64,761,728 | Listing only |

The October file is gzip-compressed JSONL: every decoded line through EOF was a JSON object, and the stream completed without gzip/UTF-8/JSON errors. Its 8,388,608-byte prefix yielded 104,988 complete records. Both the October and full-file prefixes expose the **same 13 fields and observed types**, including `mean_word_confidence`. This is evidence of compatible observed schemas, not proof that every record in the full release or other months has the same schema. Prefix probes deliberately discard the final incomplete line and do not claim gzip integrity for the whole remote object.

## Observed schema

JSON strings map to Python `str`; decimal JSON numbers here map to Python `float`. Missing means the key is absent; null means explicitly `null`. **No explicit null values were observed in any field in the development sample.** Optional keys must still be handled as nullable by downstream code, since a sample cannot guarantee future absence of nulls.

| Field | Observed Python type | Missing count (%) | Explicit null (%) | Example | Meaning / use |
|---|---|---:|---:|---|---|
| `content` | str | 0 (0.000%) | 0.000% | `Election day which is actually the scary than a calendar tha…` | ASR transcript; text search input. Empty strings are present. |
| `callsign` | str | 0 (0.000%) | 0.000% | `KABC` | Station label; filter and context boundary. |
| `city` | str | 0 (0.000%) | 0.000% | `Los Angeles` | Station city metadata; filter (not necessarily speaker location). |
| `state` | str | 0 (0.000%) | 0.000% | `CA` | Station state metadata; filter. |
| `show_name` | str | 42,914 (19.101%) | 0.000% | `McIntyre In the Morning` | Show label; optional filter. Distinct labels are not verified programme identities. |
| `signature` | str | 15,379 (6.845%) | 0.000% | `05736744` | Short content-derived signature; optional duplicate candidate only, not a unique ID. |
| `studio_or_telephone` | str | 0 (0.000%) | 0.000% | `S` | Observed S/T classifier labels; retain as metadata. |
| `guessed_gender` | str | 0 (0.000%) | 0.000% | `M` | Observed M/F imputed labels; not verified demographic ground truth. |
| `segment_start_time` | float | 0 (0.000%) | 0.000% | `1541001607.14` | Fractional Unix epoch seconds; selection and chronology. |
| `segment_end_time` | float | 0 (0.000%) | 0.000% | `1541001615.16` | Fractional Unix epoch seconds; duration and context. |
| `speaker_id` | str | 0 (0.000%) | 0.000% | `S1` | Diarization label such as S1; identity scope unresolved. |
| `audio_chunk_id` | str | 0 (0.000%) | 0.000% | `2018-10-31/KABC/15_59_59/0` | Full path-like identifier; unique per record in this sample. |
| `mean_word_confidence` | float | 213,425 (94.995%) | 0.000% | `-1.0` | Undocumented field; present only on empty text, always -1.0 in this sample. |

`mean_word_confidence` is absent from the official README field list. All 11,244 occurrences have value `-1.0` and empty content; no populated-transcript confidence scores were observed. Treat this as an observed sentinel, not a usable calibrated confidence measure. Present signatures are eight hexadecimal-character strings in the examples and all have length eight; the README calls them the initial “8 bytes” of a normalized-content hash. Do not infer an eight-byte value from the observed string length or reconstruct the algorithm without further verification.

## Timestamp semantics

- The official README identifies Unix timestamps; actual numeric magnitudes and date conversion corroborate **seconds**, including fractional seconds, rather than milliseconds.
- `1541001607.14` → `2018-10-31T16:00:07.140000+00:00`; corresponding end `1541001615.16` → `2018-10-31T16:00:15.160000+00:00`. The full-file first record starts at `1540944205.0` → `2018-10-31T00:03:25+00:00`.
- Both timestamp fields are present, finite, and valid in every development record. Sample durations range from 1.5 to 20.0 seconds; mean 9.116 seconds, median 8.31 seconds. No zero/negative durations or timestamps outside 2018–2019 were observed.
- UTC is the unambiguous representation of Unix epoch seconds. No explicit timezone field or station-local timezone mapping exists in these records; local civil-time interpretation was not validated.
- The initial October chunk-date block includes 1,529 starts on November 1. Monthly filename/chunk date is therefore not a strict UTC-start-time boundary. Cross-month completeness will need testing before generalizing this sampler across monthly boundaries.

## File ordering

- Initial October chunk-date block: 534,622 records labelled `2018-10-31` in the identifier path; the next record belongs to `2018-10-30`. The initial day is not the start of October. [Density report](density.json) records this probe.
- The selected sample has 2,373 adjacent start-time regressions. Of those, 2,215 occur within the same callsign, at different parent-path boundaries. Therefore sorting only by station or trusting file position does not establish time order.
- The sample contains 159 contiguous station blocks and 158 station transitions, with no station reentry inside the selected interval. Stations share overlapping clock times but are not alternated snippet-by-snippet in this sample. Across the larger source, date/station blocks recur; no global station or chronology guarantee is assumed.
- Sampling scanned all 19,780,229 October records through EOF, not just the first matching day block. No records outside the initial day block matched the selected interval (its hourly total equals the final sample total). Source order is preserved.

## Broadcast/context relationships

Findings are quantified in [context audit](context_quality.json). The parent-path probe investigates identifiers; it does not create windows or define the final reconstruction algorithm.

- **Full `audio_chunk_id`:** all 224,669 values are unique, one per sample record. No adjacent records have an identical full value. This differs from a literal expectation that the full ID repeats for multiple snippets.
- **Candidate parent path:** removing the last slash component yields 11,443 groups such as `2018-10-31/KABC/15_59_59`. The final component is numeric and varies across neighbouring snippets. Groups contain a median of 16 records, maximum 84; their observed timestamp spans have median 153.76 seconds and maximum 786.35 seconds. These are observed spans, not verified source-audio durations.
- All parent groups are contiguous in this sample and each belongs to exactly one callsign. Among 213,226 adjacent pairs sharing a parent, there are no start-time regressions or negative gaps. There are 157,924 zero gaps and 55,302 positive gaps; positive gaps may represent omitted speech/silence or processing effects, which text alone cannot resolve. Across all such pairs, median gap is 0, p95 3.05 seconds, p99 13.22 seconds, maximum 613.21 seconds.
- Numeric suffixes fail to increment by exactly one in 28 same-parent adjacent pairs. Do not assume complete contiguous numbering.
- Four parent groups contain multiple show values (including missing values); a parent boundary is not a guaranteed programme boundary. 10,417 parent groups contain multiple speaker labels.
- 131 distinct speaker labels occur; 128 recur across multiple parent groups. Repeated labels within a parent are compatible with diarization turns, but no audio validation was done. Cross-parent and cross-station identity is **not established**. `S0` cannot be treated as a corpus-wide person identifier.
- Different parent paths can overlap: sample lines 53→54 move from `KABC/15_59_59/52` at `1541002103.64` to `KABC/16_00_00/0` at `1541001607.29`, backwards almost 496 seconds. This may reflect overlapping captures; whether they represent duplicated audio cannot be proven from the identifier alone. Same-station adjacency gaps range from −608.66 to +3001.83 seconds.
- Preserve original full IDs, candidate parent strings, callsign, timestamps, speaker/show metadata, source object checksum, and original line numbers. They provide evidence for later reconstruction; no single field is yet a validated broadcast-window identity.

Unresolved for Phase 2: exact parent/audio capture semantics; scope/reset rules for speaker labels; cause of overlapping captures and large gaps; treatment of repeated/syndicated material; correctness of show metadata; and cross-file/cross-month boundary completeness. No final context-window algorithm has been implemented.

## Data quality

All counts below use 224,669 records. [Machine-readable quality report](sample_quality.json) includes field examples, distributions, categorical counts, and hourly density. Percentiles use nearest rank; word length uses whitespace splitting, not a future search analyzer.

| Check | Count | Rate |
|---|---:|---:|
| Empty/whitespace-only content | 11,244 | 5.005% |
| Missing/null content | 0 | 0.000% |
| Missing callsign | 0 | 0.000% |
| Missing show_name | 42,914 | 19.101% |
| Missing city/state | 0 | 0.000% |
| Missing start/end timestamps | 0 | 0.000% |
| Missing audio_chunk_id | 0 | 0.000% |
| Missing signature | 15,379 | 6.845% |
| Explicit null values | 0 | 0.000% |
| Malformed JSON lines | 0 | 0.000% |
| Duplicate complete records (excess) | 0 | 0.000% |
| Duplicate signature records (excess beyond first; missing excluded) | 76,547 | 34.071% |
| Very short transcripts (≤2 words, including empty) | 20,980 | 9.338% |
| Long transcripts (>200 words) | 0 | 0.000% |
| Transcripts >1,000 characters | 0 | 0.000% |
| Invalid timestamps / negative or zero durations | 0 | 0.000% |
| Replacement/control/surrogate characters | 0 | 0.000% |
| Non-ASCII content | 0 | 0.000% |

There are 21,249 repeated non-missing signature values and 76,547 excess records sharing signatures. 16,882 signatures map to more than one distinct exact transcript string. Normalized hashes and short strings are not proof of identical content or unique broadcasts. No complete-record duplicates were observed. The complete October parsing pass also encountered no malformed JSON lines, invalid UTF-8, or gzip integrity errors; it did **not** compute all quality metrics over the month.

| Length | Mean | Median | p90 | p95 | p99 | Maximum |
|---|---:|---:|---:|---:|---:|---:|
| Characters | 137.217 | 123 | 278 | 310 | 360 | 531 |
| Whitespace words | 25.695 | 23 | 52 | 58 | 68 | 96 |

Automated encoding checks are narrow: ASCII-only text does not establish correct transcription, absence of ASR errors, or source-audio fidelity. No acoustic or human transcription-accuracy audit was performed. The interval is a development sample, not a statistically representative estimate of the six-month corpus.

## Development sample

- Source: `s3://radio-talk/v1.0/monthly/2018_10.json.gz`.
- Selection: start **2018-10-31T16:00:00Z** inclusive (`1541001600`); end **2018-11-01T00:00:00Z** exclusive (`1541030400`), evaluated on `segment_start_time`.
- Records: **224,669**; callsigns: **159**; non-missing distinct show strings: **187**; cities: **122**; states: **35**.
- Output: `data/dev_sample.jsonl`, **97,325,521 bytes** (uncompressed). Large source/sample/provenance files remain local and Git-ignored.
- Earliest observed start: `2018-10-31T16:00:00Z`; latest observed end: `2018-10-31T23:50:18.79Z`. The requested interval ends at midnight but no selected snippet reaches its final ~9 minutes 41 seconds. Absence of snippets is not proof of absence of broadcasts or event discussion.
- Interval selection was made after the initial-day density probe showed 534,622 records and 224,669 in the final eight hours. It fits the 100k–250k target, retains every qualifying station/record in the source, and offers genuine temporal adjacency. October 31 provides a Halloween/pre-election period for later sanity checks; no keyword or event-content selection was used. A specific major-event overlap was not required or validated.
- Original fields and source order are preserved. The uncompressed output uses deterministic compact JSON serialization. Each sample line has a corresponding original 1-based line in `data/dev_sample.jsonl.lines.txt`.
- [Committed sample manifest](sample_manifest.json) records source/sample/provenance hashes and counts; a matching sidecar is beside the local sample. Source SHA-256: `5f683e4431ea7ba1a70dde2a3d76635d9289fdb61887d30dc9f925416c756395`; sample SHA-256: `e90a6fcc2ec78df72fde52dbc72ddddc70081dcfbbe7c7f6a78f619083bbc524`.

Exact reproduction from the repository root after setup:

```sh
.venv/bin/python -m radiotalk_processing.scripts.download --month 2018_10 --output data/2018_10.json.gz
.venv/bin/python -m radiotalk_processing.scripts.create_sample --input data/2018_10.json.gz --output data/dev_sample.jsonl --start 2018-10-31T16:00:00Z --end 2018-11-01T00:00:00Z
.venv/bin/python -m radiotalk_processing.scripts.analyze --input data/dev_sample.jsonl --output docs/sample_quality.json
.venv/bin/python -m radiotalk_processing.scripts.inspect_context --input data/dev_sample.jsonl --output docs/context_quality.json
RADIOTALK_SAMPLE=data/dev_sample.jsonl .venv/bin/python -m pytest -q --run-local-data
```

Skip download when the source already exists. Add `--overwrite` to the sampling command only when deliberately regenerating outputs. The source is scanned through EOF, so this takes longer than a prefix extraction but establishes complete selection from this source. Full-month parsing here is not database ingestion.

## Implications for later indexing

- Retain text and keyword-like metadata as observed; preserve absent-versus-empty semantics. Show/city/state labels need validation before interpreting them as unique entities.
- Normalize numeric timestamps as fractional epoch seconds and use explicit UTC boundaries. Filename dates and raw file order are insufficient for chronological filtering.
- Keep original provenance and IDs. Full `audio_chunk_id` behaves as a snippet identifier in this sample; investigate parent paths and overlap before constructing broadcast context.
- Empty content, missing signatures, non-unique signatures, and overlapping time ranges require explicit treatment before interpreting result counts. Matching snippets, contextual windows, and actual term/phrase occurrences remain different measurements.
- A single interval cannot establish corpus-wide distributions or all schema variants. Other monthly files and edge cases should be validated deliberately in later authorized work.

## Phase 1 validation and boundary

The local environment and documented setup/acquisition/sampling/audit/test commands were exercised. The final suite has 32 passing tests with the real-data option enabled (31 pass and one integration test skips by default). Tests use small committed synthetic fixtures plus the optional local sample; no corpus download is performed by tests. No unresolved test failures remain.

Only source code, tests, instructions, dependency pins, and small evidence reports belong in the Phase 1 commit. No OpenSearch/Elasticsearch/Docker installation, index, database, UI, Boolean engine, embedding, LLM transcript processing, or final context-window algorithm was created. `docs/architecture.md` and `docs/search_semantics.md` are intentionally deferred to Phase 2. Stop after the Phase 1 Git checkpoint.

## Sampling and ASR limitations — Phase 6 review

The RadioTalk paper describes a release containing alternating ten-minute periods
per station, approximately 50% of utterances, rather than uninterrupted coverage.
It distinguishes an initial random panel of 50 stations from 242 later additions
focused on research interests and not intended to be nationally representative.
The reported ASR word error rate was approximately 13.1% on a particular held-out
human-transcribed evaluation set. This is not a measured error rate for our
sample, every station, or every query term. [RadioTalk paper, sections 3–4](https://arxiv.org/pdf/1907.07073).

The initial selection excluded stations without online streams, Alaska/Hawaii,
and low-power FM stations, then stratified the eligible stations by band, region,
city station density and battleground-state status. Some original stations later
stopped streaming or changed format. [Official sampling description](https://github.com/mit-ccc/RadioTalk#initial-station-sample).

Our October 31 eight-hour selection adds another restriction. Raw transcript counts
cannot be treated as nationally representative radio attention or audience exposure.
Missing intervals are not zero discussion; multiplying counts by two does not
repair station composition, outages, syndicated repetitions, overlapping captures,
or ASR errors. Appropriate denominators, weights, coverage validation and query
precision/recall work are separate research tasks. Geography describes stations,
not necessarily speakers or audiences. A lexical match does not prove discussion
of a curated event, and absence of a match does not prove silence about it.

The [Phase 6 audit](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase6.md) independently reconciled all approved sample records
and windows, re-ran ingestion in an isolated namespace, and verified selected
transcripts directly against the source archive. That establishes implementation
correctness under the documented lexical contract, not acoustic ground truth.
