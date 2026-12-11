# Phase 6 — independent pre-release audit

**GO for a controlled, single-user one-month scale test.** This is approval of the
prototype's readiness to be measured at that scale, not a claim of month-scale
performance, national representativeness, or production readiness. The next run
needs a separate corpus/alias/work namespace, capacity monitoring and retained
source/build/result evidence. No month was downloaded or ingested in this audit.

Audit measurements collected on 2026-11-06; final revalidation and closure on
2026-11-18. Coverage: repository code, scripts, tests, policies, mappings, schemas,
examples and documentation; the existing local OpenSearch 3.7.0 / Lucene 10.4.0
service; the complete approved eight-hour development sample; and the Streamlit
interface. Earlier reports were treated as comparison material, not correctness
oracles. [Machine-readable evidence](phase6_results.json) records both existing and
freshly rebuilt sample checks, benchmarks, source examples and export hashes.

## Findings and corrections

| Finding | Before | Correction and evidence |
|---|---|---|
| Invalid lower-level date bounds | `SearchBackend.search('Trump', 'snippets', start='', limit=0)` silently returned all 7,212 hits. Main `RadioTalkSearch` already rejected it, but the older CLI/backend did not. | Validate every supplied bound before network/query work. Blank/non-string bounds fail. Regression tests cover both start and end. |
| Malformed timezone offsets | `parse_time('2018-10-31T16:00:00+00:60')` became 15:00 UTC; `+01:99` also silently shifted the time. | Reject out-of-range offset hours/minutes. Valid offset-aware and nanosecond query handling remains unchanged. |
| Completed build reuse trusted too little identity evidence | Matching metadata hash/counts could republish a replaced UUID, an unblocked completed index, or a count response with a failed shard. | Compare stored UUIDs, require completed builds to remain write-blocked, and reject failed count shards before alias publication. Fault injection against pre-audit and corrected code reproduced all three differences while intercepting every write. |
| Methodology documentation omitted important release sampling details | Existing notes discussed the development interval but did not adequately explain the released corpus's temporal and station sampling. | Added sourced limitations to [data notes](data_notes.md#sampling-and-asr-limitations--phase-6-review). |

No query dialect, analyzer, context policy, index mapping, deduplication rule or
measurement definition changed. The normal development aliases still identify
build `4e8c19bca40989fd`. Source-code hashes correctly differ after fixes. A fresh
sample replay produced build `b1d5ad6ee69453aa` in isolated audit aliases, with
identical source identities, context memberships and eight query answers. Its
completed-build reuse also passed. Temporary audit indexes were removed after
verification; source files, normal development indexes and local reports remain.
After the interrupted session, the existing service was restarted on November 18;
the original UUIDs and counts were unchanged, and all 346 tests passed again
with zero skips. No additional corpus ingestion was needed.

## Coverage of the requested audit

| Area | Verification and result |
|---|---|
| 1. Ingestion | Fresh streaming/external-sort/bulk replay of **only** `dev_sample.jsonl`; 0 quarantines; completed and reused successfully. Existing synthetic gzip/error/retry tests also pass. |
| 2. Record counts | Independently enumerated all 224,669 snippets and 46,406 contexts in both builds. No missing, repeated or unexpected source identities; all 11,244 empty records retained. |
| 3. Timestamps | Every indexed sample start/end compared with source epoch seconds and exact UTC strings; sorting, half-open bounds, offsets and boundary fixtures checked. Invalid-bound defects above fixed. |
| 4. Snippet provenance | Every indexed `original_record`, content hash, source checksum/URI/line, ID and selected metadata checked against the sample and line sidecar. Archive SHA-256 verified; 33 selected original archive records compared directly. |
| 5. Context construction | Independent SQLite-ordered implementation of the documented policy reconstructed every membership and context ID. All joined strings, member offsets, time endpoints, metadata homogeneity and snippet backreferences checked. |
| 6–8. Boolean, phrases, negation | Live execution of 25 original and 23 later synthetic specifications; independent explicit predicates over the entire source sample for eight representative queries; manually inspected cross-boundary phrase and negation cases. |
| 9. Metadata filters | Exact station/state/city/show, OR within fields, AND across fields, case sensitivity, unknown show and contradictory filters exercised in live tests. Source metadata reconciliation covers every indexed record. |
| 10. Date filtering | Inclusive lower/exclusive upper snippet starts; full-member context eligibility; partial-window diagnostics; UTC hour/day/week attribution and exact UI overrides exercised. No implicit context trimming. |
| 11. Occurrences | Independent source-derived counts agree with production positional counts in all three scopes for all eight audit queries, including repetitions, prefixes and cross-snippet phrases. |
| 12. Matching documents | Counts reconciled with independent source predicates and exhaustive enumeration. Document frequency is never substituted for occurrence totals. |
| 13. Aggregations | Document timeline/metadata totals, occurrence totals/timelines/metadata, and constituent totals reconcile. Live synthetic first-token ownership tests distinguish occurrence time from context start, including Unicode offsets and hour boundaries. |
| 14. Highlighting | Browser fragments inspected; HTML escaping/hostile-text tests pass. Highlights remain explicitly approximate presentation aids, not occurrence evidence. |
| 15. Context retrieval | All context member IDs/backreferences validated. Live ordered source retrieval and same-parent expansion tested; browser shows expanded-only and other-window labels. |
| 16. UI | Real browser submission, population switch, context expansion, exact request and downloads exercised; AppTest covers phrases, filters, weekly buckets, date edges, failed-query stale-result removal and connection errors. |
| 17. CSV/JSON | Actual browser downloads parsed: 3,201 aggregate rows and 5 returned context excerpts. IDs/text and counts match JSON. Audit also round-trips JSON and reconciles aggregate/excerpt CSV for eight queries, including zero results. |
| 18. Reproducibility | Source/sample/sidecar hashes, independent deterministic context reconstruction, fresh rebuild, reuse, repeat query results and receipt/tampering tests. Physical UUIDs, executed arguments, policies and execution code hashes remain recorded. |
| 19. Tests | Baseline: 332 passed live. After fixes: **346 passed, zero skipped**, using the fresh environment. Offline: **275 passed, 71 optional integrations skipped**. |
| 20. Clean setup | Created a new Python 3.12 venv; installed pip 26.0.1 and the full lock, editable UI package with no build isolation/dependency re-resolution; `pip check` passed. Full suite then passed from that venv. Existing native OpenSearch reused; no clean OS, Linux/HPC provisioning or fresh engine install is claimed. |

The independent audit is [`radiotalk_processing/experiments/audit_phase6.py`](../radiotalk_processing/experiments/audit_phase6.py).
It does not reuse production context construction, Boolean evaluation or positional
counting. It derives tokens from 39,846 observed source word forms through the
pinned analyzer, then uses explicit predicates and independent span enumeration.
This is an ASCII-development-sample check, not an alternate production tokenizer
or a general Lucene parser. It streams records through SQLite and enumerates indexes
through scroll, independently of the production PIT pagination. Linguistic
correctness still depends on the named engine analyzer; acoustic accuracy is not
established by agreement between these paths.

## Manual source verification

Original line numbers below refer to the decompressed October source, not the
sample's row numbers. All 33 records in the three selected windows were read from
the existing compressed archive and matched to their indexed/source counterparts.

- **KABC, line 1302:** three standalone `Trump` tokens plus one possessive
  `Trump's`. The analyzer retains the possessive as a different token. This is one
  matching snippet with three measured `Trump` occurrences, not four mentions and
  not one occurrence. The surrounding window also contains another Trump token.
- **KVEL, lines 181645–181646:** one snippet ends with “on election”; the next
  begins “Day at a White House event”. The join has zero temporal gap. The phrase
  is a context hit but neither of those individual snippets matches the phrase.
  Full source text contains obvious recognition corruption; the audit establishes
  lexical provenance, not the wording of the underlying audio.
- **KABQ, lines 3186–3187:** the first contains Trump and Canada; the second
  contains Trump without Canada. An ID-restricted `Trump NOT Canada` query matches
  line 3187 but excludes its containing context. Neighbor expansion must not turn
  that context into a hit.

These purposive examples test known failure modes. They are not a random semantic
precision/recall study. No audio transcription validation was conducted.

## Counts and benchmark

Each complete-analysis run includes exhaustive counts, all metadata/timeline
aggregations, one excerpt per population and 60-second display expansion. Three
sequential runs per query used the existing warm local node; no cache flush was
performed. A browser query was also exercised during the overall audit, so these
are development latency observations, not an isolated load or concurrency study.
The separate document-search pair includes full metadata aggregations. Excerpt
limits do not cap occurrence work.

| Query | Snippet matches | Context matches | Complete analysis median (seconds) |
|---|---:|---:|---:|
| `Trump` | 7,212 | 4,634 | 5.709 |
| `"Donald Trump"` | 975 | 850 | 1.019 |
| `Trump OR president` | 11,547 | 6,398 | 9.799 |
| `Trump AND border` | 311 | 530 | 0.813 |
| `(Trump OR president) AND border NOT Canada` | 602 | 832 | 1.161 |
| `"election day"` | 749 | 702 | 0.957 |
| `elect*` | 6,476 | 4,615 | 5.231 |
| Absent literal | 0 | 0 | 0.045 |

The observed complete-analysis range was 0.044–10.560 seconds; document-search
pair medians were approximately 0.009–0.033 seconds. Counting dominates these
requests. No month-scale latency can be inferred from these numbers alone.

`Trump` has **8,554 occurrences in 7,212 matching snippets**. `"election day"`
has **794 occurrences in 749 matching snippets**, **800 occurrences in 702 matching
contexts**, and **794 occurrences within their constituent snippets**. Six phrase
spans cross permitted snippet joins. These counts are neither broadcast counts
nor unique-event counts. Avoid an unqualified “mentions” label; name the target,
unit, selected population and counting rule.

The fresh sample ingest took **64.75 seconds**, with **112,787,456 bytes** Python
peak RSS, **513,351,680 bytes** SQLite staging, and **448,212,019 bytes** combined
primary store at completion. JVM peak ingest memory was not measured. Roughly
723 GiB filesystem space was available at inspection; that is a point-in-time
observation, not a reservation or a month-capacity guarantee.

## Reproduce without acquiring more corpus data

Follow [deployment.md](deployment.md) for the environment and existing node. Run
from the complete checkout, with the approved sample and its two sidecars intact:

```sh
RADIOTALK_SAMPLE=data/dev_sample.jsonl \
RADIOTALK_OPENSEARCH_TEST_CONFIG=config/opensearch/local.json \
RADIOTALK_REAL_ANALYSIS_CONFIG=config/opensearch/local.json \
RADIOTALK_STREAMLIT_TEST_CONFIG=config/opensearch/local.json \
  .venv/bin/python -m pytest -q
.venv/bin/python -m radiotalk_processing.experiments.audit_phase6 \
  --config config/opensearch/local.json --sample data/dev_sample.jsonl \
  --archive data/2018_10.json.gz --runs 3 --output data/phase6/audit.json
```

The audit refuses sample manifests over 250,000 rows, validates the existing
archive hash, and reads only enough decompressed archive lines to verify selected
examples. It downloads nothing and ingests nothing. Detailed run artifacts are
ignored under `data/phase6/`; the compact evidence is committed. Replaying ingestion
requires a deliberately separate profile/alias/work directory as in the deployment
runbook. Existing historical reports remain unchanged and refer to their original
code hashes, test counts and phase boundaries.

## Remaining limits and scale-test gate

- Read [sampling and ASR limitations](data_notes.md#sampling-and-asr-limitations--phase-6-review)
  before interpreting counts. No weighting, audience denominator, deduplication,
  relevance classifier or ASR correction is implemented. Term/phrase counts alone
  cannot establish topic prevalence, sentiment, agreement or unique speech.
- Contexts are disjoint policy windows, not validated conversations. Caps, gaps,
  missing transcripts and parent boundaries can lose phrase/AND matches. Unknown
  shows and scoped speaker labels have the meanings already documented.
- Count jobs are synchronous, without durable checkpoints, cancellation/resume or
  a shared concurrency controller. Broad month queries may take minutes or fail;
  the UI will wait. Use one operator and CLI output for the first scale test.
- CSV/JSON transcript exports are bounded excerpts; aggregate exports are complete.
  Individual occurrence-span exports and full-hit asynchronous exports are absent.
  CSV formula protection intentionally changes some cell text; JSON retains it.
- The old development-sampling helper uses floating-point seconds and microsecond
  datetime formatting. It is verified for the approved whole-second selection and
  observed source precision, not arbitrary nanosecond sampling. Direct ingestion
  and search use decimal/nanosecond handling. Do not use that helper to generate a
  new high-precision scientific selection without a separate precision check.
- Linux/HPC instructions remain reviewed recipes, not installations verified in
  this audit. The lock is version-pinned but lacks artifact hashes; the package
  requires a complete editable checkout. A fresh Python environment is not a
  clean-host deployment proof.
- Month-wide schema, cross-file UTC boundary completeness, recovery after host
  failure, remote latency and multi-user load remain untested. Write blocks and
  UUID checks assume an administratively controlled service; an administrator can
  still alter an index. Keep backed-up source and build evidence.

For the later one-month test: select the monthly object explicitly, retain the
sample build, use a new namespace, provision disk for indexes plus staging/merges
and backups, and record elapsed time, peak RAM/JVM/disk use and representative
narrow/broad queries. Reconcile every source/context/member count and all output
units before considering any wider rollout. The approximate 37 GiB primary / 42
GiB staging illustration in [scaling.md](scaling.md) is planning evidence only.
No next phase was started.
