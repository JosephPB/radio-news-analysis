# Testing and GitHub Actions

The maintained radio and chunking libraries, operational CLIs and Streamlit app
have unit or integration tests. The default CI path needs no private corpus,
credentials, existing indexes, model downloads, macOS services or AWS access.

## Run the same checks locally

Use Python 3.12 or 3.13 for the complete development lock. NumPy 2.5.4 in that lock
requires Python 3.12; the core package retains its Python 3.11 minimum, checked
separately in CI.

```sh
python -m pip install -r requirements-dev.lock
python -m pip install --no-build-isolation --no-deps -e .
python -m pip check
python -m pytest -q -m 'not opensearch and not local_data' \
  --cov --cov-fail-under=70 --cov-report=term:skip-covered \
  --cov-report=xml --cov-report=html --junitxml=artifacts/junit.xml
```

Coverage is branch-aware and includes subprocess command tests. XML, HTML and
JUnit reports are written under ignored `artifacts/`. Import-only compatibility
wrappers are covered, but the normal `if __name__ == '__main__'` guards are excluded
from coverage accounting.

## Disposable OpenSearch integration

The [CI workflow](../.github/workflows/ci.yml) starts OpenSearch **3.7.0** in Docker
and checks the **Lucene 10.4.0** pin before running tests. It uses
[the CI profile](../config/opensearch/ci.json), isolated random index names and
loopback port **19200**, rather than a researcher’s existing indexes. The Linux
runner configures `vm.max_map_count` before starting the container.

To reproduce with Docker locally:

```sh
docker run --detach --name radiotalk-ci \
  -p 127.0.0.1:19200:9200 \
  -e discovery.type=single-node \
  -e DISABLE_INSTALL_DEMO_CONFIG=true \
  -e DISABLE_SECURITY_PLUGIN=true \
  -e 'OPENSEARCH_JAVA_OPTS=-Xms1g -Xmx1g -XX:ActiveProcessorCount=2' \
  opensearchproject/opensearch:3.7.0

# Wait for the node to be ready before executing the tests.
curl --fail 'http://127.0.0.1:19200/_cluster/health?wait_for_status=yellow&timeout=60s'
RADIOTALK_OPENSEARCH_TEST_CONFIG=config/opensearch/ci.json \
RADIOTALK_REQUIRE_OPENSEARCH=1 \
python -m pytest -q -m 'not local_data' --cov --cov-fail-under=85 \
  --cov-report=term:skip-covered --cov-report=xml --cov-report=html \
  --junitxml=artifacts/junit.xml

docker rm --force radiotalk-ci
```

The full CI job runs both offline tests and real-engine tests in one coverage run.
A missing required integration profile fails the job; endpoint/version failures
are test failures rather than skips. GitHub Actions collects logs and removes the
container even when a test fails. The security-disabled configuration is only for
this disposable loopback test node; production profiles are unchanged.

Docker settings follow the [official OpenSearch Docker guide](https://docs.opensearch.org/latest/install-and-configure/install-opensearch/docker/).
The workflow uses the maintained [checkout](https://github.com/actions/checkout),
[Python setup](https://github.com/actions/setup-python) and
[artifact upload](https://github.com/actions/upload-artifact) actions.

## What the tests cover

| Area | Tests and data |
|---|---|
| Source reading, dates, hashes, deterministic sampling | `test_io`, `test_sample`, `test_analyze`, `test_context`; synthetic JSONL/gzip and production-generated sample sidecars |
| HTTP transport and deployment profiles | `test_client_transport`, `test_download`, `test_deployment_profile`; retries, host rotation, authentication, transient/fatal failures, partial downloads and bulk flushing |
| Normalization, context boundaries and ingestion | `test_ingest_backend`, `test_phase2_*`, `test_live_opensearch`; synthetic source records, immutable publication, reuse and snapshot checks |
| Boolean queries, occurrences and saved events | `test_query_backend`, `test_analysis`, `test_saved_events`, `test_phase3b_counts`, `test_live_analysis`; hand-annotated truth tables checked against the real engine |
| Monthly orchestration | `test_monthly_guards`, `test_monthly_corpus`; all six tiny synthetic monthly archives, incremental ingestion, collection verification and retry/no-redownload behavior |
| Context exports and chunking | `test_context_queries`, `test_chunking*`; synthetic boundaries plus six committed real contexts with expected passages, offsets, annotations and provenance |
| Sample-to-chunk integration | `test_sample_workflow`; production sampling -> manifests -> disk sorting -> contexts -> both chunk CSVs and HTML, with hash and atomic-publication checks |
| Real-context retrieval -> extraction | `test_portable_opensearch`; snippets reconstructed from committed real-context UTF-16 spans, indexed into a disposable node, retrieved and chunked |
| UI and research verification | `test_ui_support`, `test_streamlit_app`, `test_portable_opensearch`; UI doubles plus real disposable-index searches, error clearing and verification recipes |
| Optional semantic and legacy helpers | `test_optional_semantic`, `test_legacy_helpers`; pinned-model contract, batching and deterministic helpers with stubbed NLP boundaries, no downloads |
| CLIs, monitoring, local-node lifecycle and release probes | `test_cli_workflows`, `test_operational_tools`, `test_release_monitoring`, `test_aws_handoff`; real fixture files and mocked HTTP/OS/process boundaries |
| Installation and command compatibility | `test_repository_layout` and the build job; installed command help from outside the checkout, canonical/compatibility imports, clean sdist and wheel installation |

The maintained-code coverage gate excludes the historical `experiments/` runners
and archived `chunking.legacy` implementation. Those commands receive import/help
smoke checks; the legacy helpers also have portable tests. Their historical
whole-corpus measurements and real NLP model execution are not CI requirements.
The reusable `radiotalk.validation` and `radiotalk.october_verification` libraries
remain included and are exercised against a tiny real OpenSearch index.

The redundant structural test requiring every script function to be named `main`
was removed. Command behavior, installed entry points and the library/CLI dependency
boundary remain tested. The exporter test that previously skipped without the
ignored local development sample now uses a committed synthetic fixture.

## Optional full local sample checks

The three tests that require the full 224,669-record local sample or an already
indexed copy are marked `local_data` and excluded unless explicitly requested.
They remain useful research-validation checks; they are not required on GitHub.

Validate the existing local sample without contacting OpenSearch:

```sh
RADIOTALK_SAMPLE=data/dev_sample.jsonl \
python -m pytest -q -m local_data tests/test_integration.py
```

To include all local-only checks in a full developer run, set the relevant
`RADIOTALK_SAMPLE`, `RADIOTALK_REAL_ANALYSIS_CONFIG` and
`RADIOTALK_STREAMLIT_TEST_CONFIG` values and add `--run-local-data` to pytest.
Missing optional local prerequisites still produce a clear skip. CI never
requests these checks or downloads the RadioTalk corpus.

## Pipeline and delivery

[Tests and build](../.github/workflows/ci.yml) runs on pull requests, pushes to
`main`/`master`, version tags and manual dispatch:

1. Offline tests on Python 3.12 and 3.13; minimum **70%** combined statement/branch coverage.
2. A Python 3.11 job verifies the core API with core-only dependencies.
3. The complete portable suite on Python 3.12 with disposable OpenSearch; minimum **85%** coverage.
4. After all checks pass, build the source distribution and then its wheel,
   install the wheel in a separate environment, and verify imports outside the
   checkout. Deliver the wheel, sdist, complete repository source archive and
   SHA-256 checksums as a downloadable GitHub artifact.

Test reports are retained for 14 days; build artifacts for 30 days. No secrets,
cloud deployment or GitHub write permissions are required. The source archive is
the deployment artifact for the current checkout-based application: a wheel alone
still lacks the root resource layout required by full search/ingestion execution.
Artifacts and CI configuration do not change that supported deployment boundary.

Push the commit to GitHub to trigger the workflow; branch-protection rules can
require its test and build jobs. No production deployment is configured.

## Validation on 2026-12-11

- **570 passed**, three local-only checks deselected, with disposable OpenSearch
  3.7.0/Lucene 10.4.0: **90.23%** combined statement/branch coverage of maintained code.
- **497 passed** in the offline selection: **72.08%**, above its 70% gate.
- The full local development-sample integrity check also passed separately.
- `actionlint` 1.7.12 validated the workflow, and a clean source distribution and
  wheel build succeeded.

These runs were performed locally with Python 3.12 and a temporary native
OpenSearch node using the same engine pins. The hosted Linux/Docker matrix itself
will run on GitHub after the workflow is pushed; it has not been reported as an
already completed GitHub run.
