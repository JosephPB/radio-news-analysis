# Repository structure and command migration

## Current layout

```text
radiotalk_processing/
  src/radiotalk/       # importable radio library
  scripts/            # operational CLI entry points and compatibility wrappers
  experiments/        # historical audits, verification recipes, scale experiments
  streamlit_app.py     # research interface
chuncking/
  src/chunking/        # importable extraction library and radio adapters
  scripts/            # operational extraction CLI and compatibility wrappers
  experiments/        # bounded development-sample and fixture review commands
news_processing/      # documented placeholder
narrative_clustering/ # documented placeholder
```

`docs/`, `tests/`, `config/`, `schemas/` and `examples/` remain shared. Local
`data/` and `analysis-output/` have not moved or been regenerated. The requested
`chuncking` directory spelling is separate from the public `chunking` import API.
Future implemented domains should follow the same `src/<package>/` convention;
empty scaffolding is not needed for the current placeholders.

## Setup after moving an existing checkout

Reinstall the editable package from the repository root so its import mapping
points at the relocated chunking package:

```sh
python -m pip install --no-build-isolation -e '.[batch,chunking]'
python -m pytest -q
```

Operational commands still run from the repository root, where relative input,
profile and output paths are interpreted. Help/import checks can run elsewhere.
The public `radiotalk` and `chunking` import APIs remain available.

## Shared library functions

| Responsibility | Canonical module |
|---|---|
| Monthly archive download | `radiotalk.download` |
| Development-sample creation and streaming file hash alias | `radiotalk.sample` |
| Quality analysis and distributions | `radiotalk.quality` |
| Context adjacency inspection | `radiotalk.context_quality` |
| Release prefix probing and pinned October release facts | `radiotalk.release` |
| Profile configuration | `radiotalk.profiles` |
| Four-field event YAML validation | `radiotalk.query_definitions` |
| Context CSV fields, export and daily charts | `radiotalk.context_export` |
| Monthly ingestion orchestration and verification | `radiotalk.monthly_corpus` |
| Development-query verification and October checks | `radiotalk.validation`, `radiotalk.october_verification` |
| Process/node monitoring helpers | `radiotalk.monitoring`, `radiotalk.local_node` |
| Retrieve contexts and publish both chunking outputs | `chunking.radio_queries` |
| Bounded offline sample extraction | `chunking.sample_pilot` |

Application/library code imports these modules directly. Libraries must not
import operational scripts or experiment packages. Command entry points retain
argument parsing and delegate to these implementations. Previous imports of
extracted functions from scripts remain re-exported for compatibility, but new
callers should use the library modules. Tests patch the module that owns a
function's implementation, rather than a compatibility re-export.

YAML validation and export-field imports do not import Pillow; plotting loads it
only when generating charts. Lexical chunking can use the `chunking` dependency
extra without requiring plotting or optional NLP models.

## Historical experiments and command compatibility

Use `python -m radiotalk_processing.experiments.<name>` for:

- `audit_phase6`, `finish_phase7_measurements`;
- `benchmark_scale`, `probe_scale_ui`, `run_month_experiment`;
- `verify_backend`, `verify_analysis` (phase-specific validation recipes).

Use `python -m chuncking.experiments.<name>` for:

- `run_chunking_sample_pilot`;
- `review_chunking_fixture_sample`.

The previous `radiotalk_processing.scripts.<name>` and
`chuncking.scripts.<name>` commands remain compatibility wrappers. Maintained
examples and internal experiment subprocess calls use the canonical names.
`radiotalk_processing.scripts.measure_process` remains an operational utility for
measuring an explicitly supplied command. `chunking.legacy` remains the optional
original Excel/mission pipeline; its mission directories belong next to
`chuncking/src/chunking/legacy.py`.

Experiment import and `--help` do not execute workloads. Running an experiment
explicitly can still read its recorded inputs and contact OpenSearch; separation
does not convert historical recipes into general production jobs.

## Paths, provenance and deployment boundary

| Original location | Current location |
|---|---|
| `src/radiotalk/` | `radiotalk_processing/src/radiotalk/` |
| `chunking/`, then `chuncking/chunking/` | `chuncking/src/chunking/` |
| `python -m scripts.download` | `python -m radiotalk_processing.scripts.download` |
| `streamlit_app.py` | `radiotalk_processing/streamlit_app.py` |

Shared resources remain at the repository root. Deployment service generation
uses the current interface path; previously generated services and external
checkouts are not rewritten. Existing indexes and historical result manifests
retain their recorded paths and hashes. Newly generated chunk-query and sample
manifests hash the library implementation in its new location, not only a thin
command wrapper. No extraction, query, context or counting behavior is
intentionally changed.

The supported deployment is a checkout plus an editable installation. A successful
wheel build does not establish standalone runtime support: resource lookup still
assumes the checkout, and root `config/` and `schemas/` are not packaged. Full
wheel deployment would require packaged defaults/schemas via `importlib.resources`
and explicit user configuration/output paths; that remains separate work.

## Validation

The regression suite covers both current and compatibility command entry points
from outside the checkout, compatibility function identity, and the rule that
library modules cannot depend on command packages. The existing real development
sample is enabled with `RADIOTALK_SAMPLE=data/dev_sample.jsonl`. Live OpenSearch
checks remain opt-in; no corpus download, ingestion or historical full-corpus
experiment is performed by this structural migration.


Validation completed on 2026-12-11:

- **433 passed, 71 skipped** with the real development sample enabled.
- All **34** operational, experiment and compatibility CLI help checks passed
  outside the checkout, both with the refreshed editable installation and with a
  wheel built from a clean source directory (editable import hooks disabled).
- Canonical and compatibility fixture-review commands produced identical counts
  and both chunk CSVs for the six committed contexts.
- The relocated offline sample pilot processed **224,669 records** into **46,406
  contexts**. The midterm query selected **830 contexts**, yielding **963 flattened
  chunks** and **805 full-Boolean chunks**; its manifest hashes the relocated
  sample-workflow implementation.
- Moved core extraction, adapter and optional legacy implementation files are
  byte-for-byte unchanged. Maintained Markdown links resolve and all Python
  sources compile. The optional legacy NLP models and live OpenSearch tests were
  not executed.


For the current CI selections, coverage gates, test matrix and local-data opt-in,
see [testing and CI](testing.md). The structural migration results above are the
record of that migration, not the current test-suite size.
