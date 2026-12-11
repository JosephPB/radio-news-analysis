# Boolean topic chunking

This package extracts topic-focused passages from longer source texts. The intended comparison uses radio passages and passages extracted from **full news articles**, with the same general functions. Length is an observed output, not a target or an equivalence claim.
No fixed word limit is imposed. Input may be a RadioTalk context or a longer text;
the reusable core has no RadioTalk, CSV, pandas, spaCy or search-service dependency.

## Layout

The folder name is `chuncking`; its reusable Python package is `chunking`, under
`chuncking/src/chunking/`. Commands run from the repository root after installing the
editable package. Operational runners live in `chuncking/scripts/`; sample and fixture experiments
live in `chuncking/experiments/`. Reusable query and sample workflows live in
`chunking.radio_queries` and `chunking.sample_pilot`.

The general core will process **full news article text** through the same functions
as radio. News ingestion belongs in `news_processing/`; future news-specific
adapters can be added here alongside the RadioTalk utilities, without duplicating
Boolean matching or extraction. `narrative_clustering/` will consume the resulting
source-linked chunks.


- `chunking.py`: nested Boolean parsing, explicit token matching, relevance,
  continuity and exact source spans.
- `utils.py`: RadioTalk batch CSV, UI excerpt CSV and analysis JSON adapters;
  member offsets, source IDs and timestamp provenance.
- `semantic.py`: optional, lazily loaded MiniLM relevance scorer.
- `pilot.py`: streaming export processing, manifest, CSV/JSONL and HTML review.
- `legacy.py` and `LEGACY_README.md`: the supplied Excel/mission pipeline, preserved
  unchanged for reference and reproducibility. Run `python -m chunking.legacy`
  with the original requirements to use it. It is not the new method.

## What the method does

1. Select the parent using the **complete nested Boolean query**. For verified
   OpenSearch exports, upstream selection is authoritative; the local check is
   diagnostic only. Raw/offline inputs use local evaluation. Metadata cannot
   satisfy a text query, and semantic relevance cannot override parent selection.
2. Split the text into sentence/semicolon/newline units. RadioTalk's joined snippet
   boundaries are therefore usable even where ASR punctuation is missing. The
   core also accepts externally supplied exact unit offsets. It does not claim to
   recover grammatical sentences from unpunctuated speech.
3. Mark units relevant if they intersect **any positive query atom**, or an optional
   semantic score reaches the threshold. For `(alpha AND beta) OR gamma`, an
   `alpha` passage remains a candidate even if only `gamma` selected the parent.
   Negative atoms are not relevance anchors. Quoted phrases remain intact and
   wildcards retain their token matching semantics. Phrases may cross unit boundaries.
4. Join relevant units across up to three intervening nonrelevant units by default.
   Four or more split the passage. Retain one surrounding unit on either side by
   default; discard the rest of long irrelevant gaps. Context expansion never
   makes outputs overlap. Configured junk units are hard barriers.
5. Label every candidate with **both matching levels**, then apply the configured
   acceptance level. `flattened_boolean` (default) accepts any positive query atom;
   `full_boolean` requires the entire nested expression to match the chunk. Both
   use identical candidates and context boundaries, so full matches are a subset
   of flattened matches. If AND evidence is separated by a long off-topic gap,
   the resulting fragments can still qualify at the flattened level. Rejected
   candidates and their flags remain in `contexts.jsonl`.

The full Boolean requirement on the **parent context never changes**; the indexed
workflow applies it in OpenSearch, without a second local gate. Flattening
means OR over positive atoms, not over individual words inside phrases, and not
turning excluded terms into keywords. For example, `"border wall" AND furlough*
AND NOT sports` flattens to `"border wall" OR furlough*` only for chunk matching.
Semantic scores can expand passages, but a purely semantic candidate with no
positive lexical atom passes neither of these two lexical matching levels.

`query_matches` remains a compatibility alias for `full_boolean_match`. Both
`full_boolean_match` and `flattened_boolean_match` appear in CSV, JSONL and review
labels. Manifest counts for the two levels overlap; do not sum them. The old
`require_chunk_query: true` setting still resolves to `full_boolean`. New code
should use `matching_level`; the CLI option overrides both config settings.

There is no lower/upper length target, generative rewriting, punctuation restoration,
question/sign-off splitting, repeated-sentence deletion, or silent deduplication.
Those radio-specific rules from the original are not universal coherence rules.
Long unpunctuated units may remain long. This limitation is visible in review and
can be addressed with a separately validated unit segmenter, without changing
Boolean selection or provenance.

Semantic scoring retains the original definition: the **maximum cosine similarity
of a unit to any topic word/phrase**, not a topic centroid. The lexical baseline and
semantic-plus-lexical method are named separately in the review. Topic words,
model commit, threshold and software versions are recorded. The semantic model
has its own input length limit; long units can be truncated internally by that
model, although extracted source text is never truncated. Inspect segmentation
before interpreting semantic results on long unpunctuated inputs.

## Boolean dialect and offsets

Supported: uppercase `AND`, `OR`, `NOT`, nested parentheses, quoted adjacent-token
phrases, token wildcards `*`/`?`, and `A NOT B` shorthand. Parenthesize mixed AND/OR:
`(A OR B) AND C`. Negative-only queries and negative-only OR branches are rejected.
Field selectors, escaping, proximity/slop, regex and boosts fail explicitly.

The local tokenizer `unicode-words-apostrophes-lower-v1` uses Unicode word runs
with internal straight/curly apostrophes, lowercased; it does not stem, fold accents
or drop stopwords. Punctuation separates tokens. Wildcards match whole normalized
tokens. Thus `war` does not match `reward`, while `furlough*` matches `furloughed`.
The 17 existing October–March event expressions are accepted.

**This tokenizer is not certified equivalent to OpenSearch/Lucene.** The original
OpenSearch retrieval and counts remain unchanged. A selected exported context
that fails the local query is retained and counted as a diagnostic disagreement
when a retrieval receipt is supplied. Without a verified receipt, local selection
remains mandatory: a mismatch is audited as `parent_query_mismatch`. Do not silently
interpret the local evaluator as a replacement for the indexed occurrence counter.

Chunk and evidence offsets are half-open **Unicode code points** into unchanged
parent text. Original RadioTalk member offsets are half-open **UTF-16 units**;
`utils.py` converts and validates them, including surrogate-pair boundaries.

## Run on a batch export

From the repository root, using the existing environment:

```sh
python -m pip install --no-build-isolation -e '.[chunking]'
python -m chunking.pilot \
  --input analysis-output/midterm_elections/contexts.csv \
  --query-file examples/context_queries/october_march/midterm_elections.yaml \
  --output-dir analysis-output/midterm_elections-chunks-v1
```

The query file's dates are preserved as **upstream retrieval settings**, not applied
as a new date filter by this command. Use the export produced for that query and
date range. The full raw input checksum and definition checksum are pinned.

Optional `--config settings.json`:

```json
{
  "max_irrelevant_units": 3,
  "context_units": 1,
  "matching_level": "flattened_boolean",
  "similarity_threshold": 0.45,
  "junk_phrases": []
}
```

For semantic relevance, install `sentence-transformers` from the supplied
[`chuncking/src/chunking/requirements.txt`](src/chunking/requirements.txt) and pass `--semantic-config semantic.json` containing
`topic_words`, a `revision` pinned to a 40-character model commit, and optionally
`model_name` (default `sentence-transformers/all-MiniLM-L6-v2`). There is no model
installation or download for the lexical pilot. A first semantic run may download
the pinned model. No LLM inference is used.

## Provenance and supported inputs

The default reader accepts the existing `contexts.csv` and UI excerpt CSV format.
For a `RadioTalkSearch` analysis JSON, pass the JSON path; only the returned
**context excerpts** are processed, not display-only neighbors or aggregate counts.
UI/JSON excerpts are explicitly marked as a **subset**, never a complete result.
JSON analysis exports are bounded UI/API artifacts and are read in memory; batch
CSV rows and pilot JSONL outputs are streamed.

Existing batch CSVs preserve parent ID, index, source checksum, ordered snippet
IDs/source lines, station/show/geography, parent times and original text. They do
not have member offsets or member times. Such inputs produce
`provenance_precision: context_only`; chunk-specific snippet IDs and times remain
null rather than being inferred from newlines.

New exports from `radiotalk_processing.scripts.run_context_queries` add `members_json` and
`context_metadata_json`. These preserve member source lines, offsets, times,
speaker metadata, context-policy/build IDs and boundary/quality flags. With these
fields, every chunk identifies exactly which members its text intersects and its
source-local offsets. Member times are **snippet-level envelopes, not word timing**.
Parent durations are not copied as chunk durations. All other supplied source
fields remain available in the provenance payload.

Longer source texts can use `chunk_text()` directly and supply ordered exact
unit offsets. Longer RadioTalk inputs must be deliberately constructed with an
explicit continuity policy and member provenance; this pilot does not silently
stitch different contexts, captures, gaps or programs together.

## Inspect outputs

- `review.html`: first 100 chunks by default (`--review-limit` changes this), with
  full original context, highlighted retained span, local Boolean truth and source
  provenance. This is a bounded convenience preview, not a representative sample.
- `chunks.jsonl`: complete passages with source spans, relevance evidence, member
  overlaps, source metadata, stable chunk IDs and run IDs.
- `chunks.csv`: compact inspection table; full provenance remains in JSONL.
- `contexts.jsonl`: every input, including rejected parents and zero-chunk cases;
  unit-level relevance scores and reasons make attrition inspectable.
- `manifest.json`: exact query/settings, file and code hashes, runtime/dependency
  versions, counts, output checksums and method limitations.
- `query.yaml`: original query definition.

Existing output directories are never overwritten or silently reused. A failed
run does not publish a completed output directory. Counts distinguish parents,
chunks, locally matching chunks and topical fragments. Chunks are not independent
broadcasts or query occurrence counts. The same source can occur under several
event queries; do not sum overlapping event populations as unique content.

## Fast small-sample development (recommended)

Routine tests use 12 hand-annotated synthetic cases plus **six committed real
contexts** (four midterm, two hurricane) in `tests/fixtures/chunking/`. They require
no October source file, OpenSearch service or embedding-model download:

```sh
python -m pytest -q tests/test_chunking.py tests/test_chunking_fixtures.py
```

The fixture manifest pins the exported source hashes, ordered context IDs and
fixture checksums. These examples test behavior and provenance; they are not a
representative or human-labelled relevance evaluation set. See the fixture README.

Generate a small review for either matching level:

```sh
python -m chunking.pilot \
  --input tests/fixtures/chunking/midterm_elections/contexts.csv \
  --query-file tests/fixtures/chunking/midterm_elections/query.yaml \
  --matching-level flattened_boolean \
  --output-dir analysis-output/midterm-small-flat
```

Use `--matching-level full_boolean` with a different output directory to inspect
the stricter subset. This processes only four contexts. There is no need to rerun
context reconstruction or the full-month corpus during routine development.

## Reproduce the original larger development pilot (optional)

No exported contexts or running OpenSearch instance were available in the local
checkout when this pilot was built. The following explicit offline path uses the
approved October 31 development sample and production normalization/context
construction, without creating an index or downloading data:

```sh
python -m chuncking.experiments.run_chunking_sample_pilot \
  --queries examples/context_queries/october_march/*.yaml \
  --output-dir analysis-output/chunking-pilot-dev-v1
```

It verifies sample/source-line checksums, disk-sorts the sample, applies the
unchanged `parent-contiguous-v1` context policy and all-member query date bounds,
then selects using the declared **local Boolean dialect**. Outputs say
`offline-no-index`, not an invented physical index. Each event gets an enriched
`contexts.csv` and a chunk review; the top-level `review.html` links all events.
The eight-hour sample cannot establish six-month event coverage. Zero results for
an event outside this sample are expected and remain visible.

## Validation and method development

Synthetic tests cover nested Boolean truth/negation, phrases across boundaries,
wildcards, satisfied-branch evidence, semantic selection gating, long irrelevant
gaps, unchanged text, optional local truth, UTF-16 provenance, old-export fallback,
HTML escaping, output atomicity and reproducible IDs. The real development sample
provides integration evidence, not proof of topical precision or semantic parity.

Before applying this to news titles/leads, inspect lexical passages and then a
pinned semantic configuration on the same inputs. Assess relevance, missing
context, topic transitions and fragmentation. Report observed length distributions
without treating equal length as the definition of comparability. Keep original
source units, curated query definitions and extraction versions for sensitivity
analysis.

## YAML → OpenSearch contexts → both chunk CSVs

This is the normal indexed-data workflow:

```sh
python -m chuncking.scripts.run_chunking_queries \
  examples/context_queries/october_march/*.yaml \
  --config .local/ec2/october-march.json \
  --output-dir analysis-output/topic-chunks
```

The example runs all 17 six-month query definitions from the repository root.
Activate the existing project environment first, or install the dependencies
with `python -m pip install -e '.[batch]'`. Set `--config` to the actual profile
for your indexed six-month corpus. The example uses the profile produced by the
[monthly corpus workflow](../docs/monthly_corpus.md). If you also want the two
standalone query definitions, add `examples/context_queries/*.yaml` as a second
argument glob. Use a fresh output directory for a new batch, or pass only titles
that are still missing when continuing a partially completed batch.

Each `contexts.csv` contains every selected context and its full unhighlighted
transcript in the `content` column, plus timestamps, source IDs, member offsets
and metadata. This is the raw context text as indexed from RadioTalk. The
chunk CSVs contain the extracted passage text and its provenance. Choose these
files when handing off data for paper analysis, and keep their manifests and
original YAML files with them. Use a CSV reader that handles quoted multiline
fields.

For a storage reference, the local development pilot exported 956 context rows
across 17 query files. Its context CSVs total 6.75 MB. Including the transcript
column adds 1.50 MB compared with leaving the column empty (about 1.57 kB per
row). At the same mix of text and metadata sizes, 100,000 exported rows would
use roughly 157 MB for text and 706 MB for the context CSVs in total. Count
rows across queries, including contexts selected more than once. Chunk CSVs,
JSONL and HTML are separate disk costs. Retrieval streams one OpenSearch page
at a time, so peak RAM depends on page size and context size. These disk figures
are development-sample measurements, and no six-month peak RAM was measured.

`--chunk-config` optionally supplies the extraction settings JSON. Optional `--semantic-config` enables the pinned semantic
scorer; `--review-limit` controls only the HTML preview. All YAML files are validated
before retrieval and duplicate titles/existing destination folders fail explicitly.

For each title, the runner writes:

```text
<title>/
  query.yaml
  contexts.csv
  retrieval_manifest.json
  manifest.json
  chunks/
    chunks_flattened_boolean.csv
    chunks_full_boolean.csv
    chunks.jsonl
    contexts.jsonl
    manifest.json
    query.yaml
    review.html
```

OpenSearch applies the complete query and date bounds to the fixed contexts. The
runner streams every selected context through the existing exact PIT pagination,
checks pinned index UUIDs/write blocks before and after retrieval, and stores the
query DSL, engine/Lucene versions, indexed metadata/analyzer policy, build IDs,
row count, timestamps and file hashes in `retrieval_manifest.json`. No metadata
credentials or connection profile are copied into it.

The chunker verifies the receipt against the CSV and original YAML, then treats
**OpenSearch parent selection as authoritative**. Local parent truth remains in
`parent_query_matches`, but is diagnostic only in this mode. Disagreements are
counted as `local_parent_disagreements`; they do not discard selected contexts.
A selected parent can still yield no lexical chunks, which is recorded separately.
Raw inputs and older exports without a receipt retain the local parent gate.
This receipt detects accidental modification or mismatched queries; it is not a
signed attestation against maliciously forged files.

Extraction runs **once per context**, including semantic scoring if enabled. Both
CSV files are written from the same passages, with identical IDs and rows for
shared chunks. The full file is the strict subset. Chunk-level full/flattened
matching still uses the named local tokenizer, not a claim of Lucene equivalence.
The runner always emits both levels, regardless of a legacy matching-level flag
in the supplied chunk config.

CSV provenance includes run/retrieval/chunk/context IDs, physical index, source
checksum, station/show/geography, exact text offsets, source-text checksum,
context/chunk snippet IDs, structured member overlaps, snippet timing envelopes,
matching evidence and original source metadata. JSON-valued columns preserve
structure. Full and flattened populations overlap and must not be added together.
`chunks.jsonl` contains the flattened population with both flags; `contexts.jsonl`
also retains zero-output contexts and rejected candidates. Paths in the nested
manifest/audit are relative to the `chunks/` directory, so moving a complete event
folder preserves references. The top-level manifest hashes every event artifact.

An event folder is published only when retrieval and chunking both succeed; a
failed event leaves no completed folder. Earlier successful titles remain if a
later query fails. Existing results are never overwritten. There is no full-corpus
load or new index construction.

To re-chunk an existing export from this runner without querying OpenSearch again:

```sh
python -m chunking.pilot \
  --input analysis-output/topic-chunks/midterm_elections/contexts.csv \
  --query-file analysis-output/topic-chunks/midterm_elections/query.yaml \
  --retrieval-manifest analysis-output/topic-chunks/midterm_elections/retrieval_manifest.json \
  --both-levels \
  --output-dir analysis-output/midterm-rechunked
```

Fast handoff tests:

```sh
python -m pytest -q tests/test_chunking.py tests/test_chunking_fixtures.py tests/test_chunking_runner.py
```

These use the six committed real contexts plus synthetic cases and mocked search
responses. They test authoritative upstream selection, unchanged local defaults,
shared IDs/subset output, query/date forwarding, multi-index snapshots, failed
pagination, changed snapshots, tampered receipts/CSV/query files, empty results,
atomic publication and source provenance. They do not execute the full October
corpus or assert live OpenSearch tokenization behavior.

## Retention annotations and coloured review

Method v4 adds explanations without changing segmentation, passage selection,
context padding, gap thresholds or imposing length limits. Each chunk now includes
`unit_annotations`: exact source offsets, unit index, matched positive atoms,
optional similarity score and one retention role:

| Role | Review colour | Meaning |
|---|---|---|
| `lexical` | Green | Unit intersects a positive query term/phrase |
| `semantic` | Blue | Unit meets the semantic threshold without a lexical hit |
| `both` | Purple | Both lexical and semantic relevance |
| `gap_bridge` | Amber | Nonrelevant unit retained between relevant units |
| `surrounding_context` | Grey | Nonrelevant unit retained before/after relevant units |

These colours describe extraction rules, not human-verified relevance. They apply
to the main passage and its position in the expandable original context. Hover
shows matches, score (when available) and offsets; an expandable annotation list
provides the same information as text. Uncoloured original text is not retained.
Semantic colours appear only when semantic scoring supplied qualifying scores.

`start_boundary_reason` and `end_boundary_reason` explain whether a passage ends
at a `source_edge`, `junk_barrier`, `irrelevant_gap` or `context_padding_limit`.
A source edge is the edge of the supplied context, not proof of a natural story
boundary. CSV exports additionally expose upstream `context_break_before`,
`context_break_after`, and `incomplete_at_selection_edge` (blank if unavailable).
Structured annotations are exported in `unit_annotations_json`.

RadioTalk member timestamps must be valid timezone-aware ISO strings with at most
nine fractional digits. Reversed intervals fail explicitly. Chunk envelopes use
parsed instants, preserving nanosecond precision and correctly ordering differing
UTC offsets/fractional representations; original timestamp strings are retained.
These remain snippet envelopes, never word-level speech times.

Generate the six-context review without any corpus scan or model download:

```sh
python -m chuncking.experiments.review_chunking_fixture_sample \
  --output-dir analysis-output/chunking-annotated-small-v1
```

Open its `review.html`; both matching CSVs are in each event subfolder. Choose a
fresh output directory for subsequent runs. The committed annotation baseline
pins pre-change spans, text hashes and matching flags, so tests verify that adding
these explanations does not change the seven passages extracted from the sample.
