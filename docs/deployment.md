# Deployment and installation — Phase 5B

For the current private AWS experiment, follow [the detailed EC2 runbook](aws.md).
It includes the portable Python helpers and cost-control/shutdown instructions.

This runbook keeps the existing search API, UI, mappings and ingestion behavior.
The supported runtime pins are OpenSearch **3.7.0**, Lucene **10.4.0**, and the
checked-in Python dependency lock on **Python 3.12**. Commands run from a complete
Git checkout. Preserve its commit and `requirements-dev.lock`; do not copy only a
wheel/venv to another host: current code reads schemas/policies/mappings relative
to the checkout. UI and search semantics remain in [Streamlit guide](streamlit.md),
[analysis API](analysis_api.md), and [search_semantics.md](search_semantics.md).

## Process placement

| Component | Lifetime and placement |
|---|---|
| Download, sampling, validation, ingestion, CLI analysis | Finite jobs on a workstation, VM or approved scheduler allocation |
| OpenSearch | Persistent service on a suitable service VM/host, with durable SSD-backed data, monitoring and backups |
| Streamlit | Persistent user-facing process on a workstation or approved web/service host; it calls the existing Python API in process |
| Python search API | Library/CLI, not a separately deployed HTTP daemon; there is no FastAPI/Uvicorn backend command |
| Slurm login nodes | Job preparation/submission and policy-permitted lightweight work, not default database/web hosts |
| Slurm compute nodes | Time-limited batch processing; not assumed suitable persistent application servers |

HPC allocation expiry, preemption, changing nodes and connectivity rules do not
provide service continuity. Keep the service tier separate even when processing
jobs run on the same institution's HPC facility. No container is required here.

## Portable environment installation

Use an existing/site-provided Python 3.12 interpreter on the target architecture.
On Ubuntu 24.04, administrators can provide `python3.12`, `python3.12-venv`,
`ca-certificates`, `curl`, and `gnupg` through their package manager. Other Linux
releases need their equivalent packages. On Mac use a normal Python 3.12 install;
no Codex runtime path is required. If `uv` is not already available, the venv
workflow below suffices; no new environment manager is required.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install pip==26.0.1
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e '.[ui]'
.venv/bin/python -m pip check
```

The lock includes pytest and the optional UI dependencies. It is a development/
reference-service environment, not a minimal server image. A backend-only install
can use `pip install -e .`, but its transitive dependency resolution is not the
complete tested lock. Never reuse macOS binary packages on Linux or an x86_64
venv on aarch64. Use separate checkouts/venvs per OS, CPU architecture and Python.

## Environment and client profile

`.env` is a **trusted shell file**, not automatically loaded by Python or
Streamlit. From the checkout root:

```sh
(umask 077; test -e .env || cp .env.example .env)
# Edit your own .env now. Then export its settings in this shell:
set -a
. ./.env
set +a
.venv/bin/python -m radiotalk_processing.scripts.configure_profile
```

The helper renders the existing JSON client profile offline and refuses to replace
an existing output file. Choose a fresh `--output` for a revised profile, review
it, then explicitly select it; this does not start a service or modify indexes.
Set `RADIOTALK_UI_CONFIG` to the same selected profile used by CLI `--config`.
Changing environment values alone does not update an already generated profile.
URLs/credentials/CA values are resolved by the existing client at process startup;
the helper stores their environment **references**, never secret values.

| Setting | Consumer and purpose |
|---|---|
| `RADIOTALK_PROFILE_TEMPLATE` | Profile helper: existing local/remote JSON template |
| `RADIOTALK_CONFIG` | Profile helper output; pass explicitly as CLI `--config` |
| `RADIOTALK_UI_CONFIG` | Existing Streamlit app's profile path |
| `RADIOTALK_OPENSEARCH_URLS` | Existing client: comma-separated origins, no spaces/embedded user/password/path |
| `RADIOTALK_OPENSEARCH_USERNAME`, `..._PASSWORD` | Existing client when profile `auth=basic_env` |
| `RADIOTALK_OPENSEARCH_CA_CERT` | Existing client: trusted CA file; empty uses standard trust |
| `RADIOTALK_SNIPPETS_ALIAS`, `RADIOTALK_CONTEXT_ALIAS` | Helper writes configurable logical index aliases |
| `RADIOTALK_SHARDS`, `RADIOTALK_REPLICAS` | Helper writes index creation settings; one node needs replicas=0 |
| `RADIOTALK_DATA_ROOT`, `..._SOURCE`, `..._SAMPLE`, `..._BUILD_DIR`, `..._OUTPUT_DIR` | Shell variables passed into existing CLI input/output/work-dir flags, not hidden application settings |
| `RADIOTALK_NODE_HOME` | Existing macOS helper state/index-data location; changing it does not migrate a running node |
| `OPENSEARCH_PATH_CONF`, `OPENSEARCH_JAVA_HOME`, `OPENSEARCH_TMPDIR`, `OPENSEARCH_JAVA_OPTS` | Native OpenSearch daemon environment, separate from Python client configuration |
| `STREAMLIT_SERVER_ADDRESS`, `..._PORT` | Streamlit listener; retain loopback unless an administered access layer is configured |

For a managed service choose `config/opensearch/remote.example.json`, a real HTTPS
origin and CA, `basic_env` credentials, and explicit aliases. Its template has one
replica; `.env.example` selects zero for a single node. Do not leave the placeholder
host in use. Client TLS verification cannot be disabled. The sample local profile
is unauthenticated HTTP explicitly restricted to loopback; it is not a remote
fallback. Use service-specific credentials/roles for ingestion versus research
reads. The UI also needs alias/mapping/settings/version reads, term vectors,
analysis, PIT creation/deletion, search, count, and source retrieval permissions;
it is not sufficient to grant only one `_search` permission.

Use separate `RADIOTALK_BUILD_DIR` directories for different endpoint/alias
namespaces. Completed staging manifests are tied to their corresponding indexes;
a copied manifest does not transfer an index to another host. If a published index
already exists, retain/reuse its original build directory and inputs. A new host
or namespace needs a fresh work directory and an intentional ingest/restore.

## Apple Silicon development Mac

The tested local installation already has the pinned node. Before installing or
starting anything, inspect it:

```sh
.venv/bin/python -m radiotalk_processing.scripts.local_opensearch status
brew list --versions opensearch openjdk@25
```

For a fresh Mac, check `brew info opensearch` **before** `brew install opensearch`.
Install through Homebrew only if the offered package is the tested 3.7.0. Formula
versions change; `brew install opensearch` is not a pinned-version recipe. If that
version is unavailable, use an institution-maintained verified 3.7.0 bottle or the
pinned Linux service below as the Mac client's remote endpoint. Do not silently
upgrade the client pins to accommodate a newer formula. The archived Mac setup
and measured JDK version are recorded in [phase3a.md](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase3a.md).

With the compatible packages available, derive paths on this Mac rather than
assuming `/opt/homebrew`:

```sh
.venv/bin/python -m radiotalk_processing.scripts.local_opensearch start \
  --home "$(brew --prefix opensearch)/libexec" \
  --java-home "$(brew --prefix openjdk@25)/libexec/openjdk.jdk/Contents/Home" \
  --heap 1g
.venv/bin/python -m radiotalk_processing.scripts.local_opensearch status
```

The optional helper uses launchd in the current GUI login session, loopback port
9200, one node, and four JVM-visible processors. Its default state is under
`~/Library/Application Support/RadioTalk/opensearch`; its separate JVM temp path
is `~/Library/Caches/RadioTalk/tmp` because a space-containing temp path failed in
the tested launcher. These are Mac-only lifecycle defaults, not application data
requirements. The helper is **not** a Linux/HPC startup script. Stop only the node
owned by this helper with `python -m radiotalk_processing.scripts.local_opensearch stop`.

## Conventional Linux VM: pinned native reference

This is a **fresh, private, single-user loopback reference installation**. The
commands are documentation templates, not a claim that Linux was provisioned in
Phase 5B. Use an unprivileged service account. No Kubernetes/Docker is involved.

The official tarball bundles its own JDK and has separate x64/ARM64 releases.
Use the [native tar installation guide](https://docs.opensearch.org/latest/install-and-configure/install-opensearch/tar/)
for distribution prerequisites; it currently shows newer releases, so retain the
project's explicit 3.7.0 pin. Official tar/signature URLs below were HEAD-checked
without downloading the binaries during this phase.

```sh
case "$(uname -m)" in
  x86_64) os_arch=x64 ;;
  aarch64|arm64) os_arch=arm64 ;;
  *) echo 'Unsupported architecture for this recipe' >&2; exit 1 ;;
esac
mkdir -p "$HOME/opt/radiotalk-downloads"
cd "$HOME/opt/radiotalk-downloads"
os_bundle="opensearch-3.7.0-linux-${os_arch}.tar.gz"
os_base=https://artifacts.opensearch.org/releases/bundle/opensearch/3.7.0
curl -fLo "$os_bundle" "$os_base/$os_bundle"
curl -fLo "$os_bundle.sig" "$os_base/$os_bundle.sig"
curl -fLo opensearch-release.pgp https://artifacts.opensearch.org/publickeys/opensearch-release.pgp
gpg --import opensearch-release.pgp
gpg --fingerprint BA81D99981191457
gpg --verify "$os_bundle.sig" "$os_bundle" || exit 1
# Continue only after checking the fingerprint and successful signature.
tar -xzf "$os_bundle" -C "$HOME/opt"
```

Check the release key fingerprint against the authoritative
[signature instructions](https://opensearch.org/verify-signatures/): for 3.x it
was `A8B2D9E04CD51FEF6AA2DB53BA81D99981191457` when inspected. Stop on a failed
verification; do not bypass it. The imported public key is not a credential.

On a fresh extracted installation, set daemon paths independently of source data:

```sh
export RADIOTALK_OS_HOME="$HOME/opt/opensearch-3.7.0"
export OPENSEARCH_PATH_CONF="$RADIOTALK_OS_HOME/config"
export OPENSEARCH_JAVA_HOME="$RADIOTALK_OS_HOME/jdk"
export OPENSEARCH_TMPDIR="$HOME/.cache/radiotalk-jvm"
export OPENSEARCH_JAVA_OPTS='-Xms1g -Xmx1g'
export RADIOTALK_OS_DATA_PATH="$HOME/.local/share/radiotalk/index-data"
export RADIOTALK_OS_LOG_PATH="$HOME/.local/share/radiotalk/logs"
mkdir -p "$OPENSEARCH_TMPDIR" "$RADIOTALK_OS_DATA_PATH" "$RADIOTALK_OS_LOG_PATH"
# Fresh private loopback node only; never overwrite an existing node config.
cat > "$OPENSEARCH_PATH_CONF/opensearch.yml" <<YAML
cluster.name: radiotalk-private
node.name: radiotalk-vm
network.host: 127.0.0.1
http.port: 9200
transport.port: 9300
discovery.type: single-node
path.data: "$RADIOTALK_OS_DATA_PATH"
path.logs: "$RADIOTALK_OS_LOG_PATH"
action.auto_create_index: false
plugins.security.disabled: true
YAML
"$RADIOTALK_OS_HOME/bin/opensearch"
```

That last command is the foreground **backend service**. It is not a batch data
job. Keep it in a service-managed session or have administrators install an
appropriate system service. Check the host's file-descriptor limits and Linux
`vm.max_map_count` against upstream requirements; administrators should make any
host-level changes. No sysctl, swap, or package-manager changes are performed by
this repository. Verify readiness/version from a second shell at the checkout,
loading the same reviewed client environment:

```sh
set -a
. ./.env
set +a
.venv/bin/python - <<'PYCODE'
import os
from radiotalk.client import Client
print(Client.from_path(os.environ['RADIOTALK_CONFIG']).version()['version'])
PYCODE
```

The loopback recipe disables the bundled Security plugin solely for a private
single-user reference node, matching the existing local client profile. **Do not
bind that configuration to a network interface or use it on a shared institutional
host.** For a reachable institutional service, administrators must retain the
Security plugin, configure valid HTTP/transport certificates and hostname/CA
verification, create scoped roles/users, and restrict network access. Use the
existing authenticated HTTPS client template. Demo certificates/users and
`curl -k` are not the documented application deployment path. Follow the official
[Security TLS configuration](https://docs.opensearch.org/latest/security/configuration/tls/).

### Persistent VM services

An administrator-owned package installation/service is preferable for shared
production operation. If using custom units, adapt these **layout examples**, not
Mac launchd paths. Do not run them as root. Persistent data/log paths and service
credentials must be owned/readable by the selected service account. An OpenSearch
unit can run the foreground binary with `Restart=on-failure` and `LimitNOFILE=65535`.
The repository does not install these units.

```ini
# Illustrative /etc/systemd/system/radiotalk-opensearch.service
[Unit]
Description=RadioTalk OpenSearch
After=network-online.target
[Service]
Type=simple
User=radiotalk
WorkingDirectory=/srv/radiotalk/opensearch-3.7.0
EnvironmentFile=/etc/radiotalk/opensearch.env
ExecStart=/srv/radiotalk/opensearch-3.7.0/bin/opensearch
Restart=on-failure
LimitNOFILE=65535
TimeoutStopSec=180
[Install]
WantedBy=multi-user.target
```

`/etc/radiotalk/opensearch.env` contains literal absolute values for the daemon
variables above. systemd does not source shell `.env` files or expand `$HOME`,
`${PWD}` and chained assignments as the example shell file does. The corresponding
UI service is independent:

```ini
# Illustrative /etc/systemd/system/radiotalk-ui.service
[Unit]
Description=RadioTalk research UI
After=network-online.target radiotalk-opensearch.service
[Service]
Type=simple
User=radiotalk
WorkingDirectory=/srv/radiotalk/app
EnvironmentFile=/etc/radiotalk/app.env
ExecStart=/srv/radiotalk/app/.venv/bin/python -m streamlit run radiotalk_processing/streamlit_app.py --server.address=127.0.0.1 --server.port=8501
Restart=on-failure
[Install]
WantedBy=multi-user.target
```

In that second literal environment file set the absolute `RADIOTALK_UI_CONFIG`,
OpenSearch URL/credential/CA settings and Streamlit telemetry settings. Store it
outside Git with restrictive permissions. Administrators can then use:

```sh
sudo systemctl daemon-reload
sudo systemctl start radiotalk-opensearch
sudo systemctl start radiotalk-ui
sudo systemctl status radiotalk-opensearch radiotalk-ui
journalctl -u radiotalk-ui -n 50
```

For private access, forward UI port 8501 over an approved SSH connection:
`ssh -N -L 8501:127.0.0.1:8501 researcher@SERVICE_HOST` (replace the host/user).
A shared web deployment needs institution-managed TLS/authentication, WebSocket
proxy support and appropriate synchronous-query timeouts. Streamlit alone is not
a user access-control boundary. Do not expose port 9200 publicly.

## Acquire/reproduce the development sample

Prefer transferring an already approved `dev_sample.jsonl` **with both** its
`.lines.txt` and `.manifest.json` sidecars. Check their hashes from the approved
manifest; preserve its bytes. If regeneration is required, the existing code
supports exactly one explicitly selected October source:

```sh
mkdir -p "$RADIOTALK_DATA_ROOT" "$RADIOTALK_OUTPUT_DIR"
.venv/bin/python -m radiotalk_processing.scripts.download --month 2018_10 --output "$RADIOTALK_SOURCE"
.venv/bin/python -m radiotalk_processing.scripts.create_sample \
  --input "$RADIOTALK_SOURCE" --output "$RADIOTALK_SAMPLE" \
  --start "$RADIOTALK_SAMPLE_START" --end "$RADIOTALK_SAMPLE_END"
```

Skip the download command if a verified complete source exists: it refuses to
replace one. Only interrupted transfers with matching validators resume. Sampling
scans the entire compressed source because file order is not global chronology;
it does not ingest the month. Sampling also refuses existing outputs unless
`--overwrite` is explicitly chosen. No download/sample recreation was run in
Phase 5B. Expected records/time/hash evidence are in [data_notes.md](data_notes.md).

Regeneration at different source paths can change manifest bytes, although sample
and original-line bytes remain the same. Source snippet identity uses release,
original source checksum and line, but event execution pins the **manifest hash**.
Do not edit hashes to force an old saved event to run. Use reviewed explicit
execution settings for a newly generated manifest, or transfer the approved
sample/sidecars unchanged. Moving a sample does not require rewriting its historic
source path: ingestion obtains its source basename from the manifest.

## Create indexes and ingest the sample

There is no separate supported empty-index initializer. The existing ingestion
command creates both physical indexes using checked-in mappings, populates them,
validates counts, write-blocks the build and atomically publishes the alias pair:

```sh
.venv/bin/python -m radiotalk_processing.scripts.ingest --config "$RADIOTALK_CONFIG" \
  --input "$RADIOTALK_SAMPLE" --corpus-id "$RADIOTALK_CORPUS_ID" \
  --work-dir "$RADIOTALK_BUILD_DIR" --bulk-actions 500
```

Do not `PUT` just the logical aliases as empty indexes; that bypasses build
metadata and publication checks. Do not copy sort/build files as an index backup.
No downloaded data are fetched by ingestion. Exact completed builds can be reused
with their matching inputs/work directory. `--resume` rebuilds an exact failed,
unpublished attempt; it does not append to a published immutable index or resume
from an arbitrary offset. Run one publication/ingestion writer per alias pair.
Do not use a multi-node Slurm allocation to independently ingest chunks into the
same aliases. Larger coverage is described in [scaling.md](scaling.md), not run here.

## Run the API, UI and tests

```sh
.venv/bin/python -m radiotalk_processing.scripts.analyze_query --config "$RADIOTALK_CONFIG" \
  --query 'Trump AND border' --term Trump --term border --limit 1 \
  --output "$RADIOTALK_OUTPUT_DIR/analysis.json"
RADIOTALK_UI_CONFIG="$RADIOTALK_CONFIG" .venv/bin/python -m streamlit run radiotalk_processing/streamlit_app.py
```

Use separate shells for foreground services. The Python API is called by these
commands; no extra backend server is started. Restart/reconnect the UI deliberately
after alias publication to select a new immutable build. An existing session may
continue to report the old pinned snapshot correctly.

Offline tests (even if `.env` set sample-related variables):

```sh
env -u RADIOTALK_SAMPLE -u RADIOTALK_OPENSEARCH_TEST_CONFIG \
  -u RADIOTALK_REAL_ANALYSIS_CONFIG -u RADIOTALK_STREAMLIT_TEST_CONFIG \
  .venv/bin/python -m pytest -q
```

Full local-sample/live validation, only on a writable dedicated test/dev endpoint:

```sh
RADIOTALK_SAMPLE="$RADIOTALK_SAMPLE" \
RADIOTALK_OPENSEARCH_TEST_CONFIG="$RADIOTALK_CONFIG" \
RADIOTALK_REAL_ANALYSIS_CONFIG="$RADIOTALK_CONFIG" \
RADIOTALK_STREAMLIT_TEST_CONFIG="$RADIOTALK_CONFIG" \
  .venv/bin/python -m pytest -q --run-local-data
```

The full suite expects the approved 224,669-record sample and 46,406 contexts.
It creates/removes uniquely named synthetic test indexes; do not use a read-only
institutional research account or an unapproved production endpoint for it.

## Institutional/HPC placement: BluePebble and Isambard

Deploy OpenSearch and the persistent UI on an institution-approved service host or
VM, or use a managed endpoint. Obtain approval for compute-node HTTPS connectivity
to that endpoint, its DNS/CA and authentication before scheduling ingestion. If
compute-node egress is blocked, run ingestion on an approved ingest/transfer host;
HPC can still perform finite sampling/validation and transfer the completed files.
A laptop SSH tunnel is not a reliable endpoint for queued unattended batch jobs.

Isambard documents shared, randomly assigned login nodes and disallows long-running
or intensive workloads there; persistent sessions can terminate. Its compute jobs
are Slurm allocations. [Login policy](https://docs.isambard.ac.uk/user-documentation/guides/login/),
[Slurm guide](https://docs.isambard.ac.uk/user-documentation/guides/slurm/).
BluePebble's ACRC guide recommends batch jobs and makes interactive compute use
conditional on local approval/private partitions; its examples are not permission
to run persistent databases. Confirm current local policy with the service team.
[ACRC interactive/batch guidance](https://acrc.github.io/HPC-community-docs/mathematics/interactive.html).

Prepare a full checkout and a Python 3.12 venv on the target filesystem using the
installation commands above. Use site-provided modules/interpreters after checking
`module avail`/site documentation; no module name, account, queue, walltime, GPU
allocation or scratch path is assumed here. Isambard has both aarch64 Grace and
x86_64 MACS hardware: build the environment for the nodes that will execute the
job. The pipeline needs CPU/disk, not GPUs. [System specifications](https://docs.isambard.ac.uk/specs/).

Use project-approved shared storage for input/output and scratch for disposable
sort/temp files only when it has enough space and survives the required job.
Isambard documents `$PROJECTDIR`/`$SCRATCHDIR` and end-of-job local storage; those
names are not assumed on BluePebble. Its working storage is not archival backup.
Preserve source checksums, sample/line/manifest sidecars, final build manifests and
result provenance in separately backed-up storage. [Storage policy](https://docs.isambard.ac.uk/user-documentation/information/system-storage/).

A finite sampling script, saved by the researcher as `sample.sbatch`, can use:

```bash
#!/usr/bin/env bash
#SBATCH --job-name=radiotalk-sample
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=4G
#SBATCH --time=01:00:00
#SBATCH --output=radiotalk-%j.log
set -euo pipefail
# Load the same approved Python module here if required by the site.
: "${RADIOTALK_REPO:?set an absolute checkout path}"
: "${RADIOTALK_ENV_FILE:?set an absolute trusted shell env path}"
cd "$RADIOTALK_REPO"
set -a
. "$RADIOTALK_ENV_FILE"
set +a
exec .venv/bin/python -m radiotalk_processing.scripts.create_sample \
  --input "$RADIOTALK_SOURCE" --output "$RADIOTALK_SAMPLE" \
  --start "$RADIOTALK_SAMPLE_START" --end "$RADIOTALK_SAMPLE_END"
```

Submit from a prepared shell with actual approved account/partition values:

```sh
export RADIOTALK_REPO="$PWD"
export RADIOTALK_ENV_FILE="$PWD/.env"
sbatch --account="$HPC_ACCOUNT" --partition="$HPC_PARTITION" --chdir="$RADIOTALK_REPO" sample.sbatch
squeue --me
```

Resource numbers are starting examples, not measured HPC requirements. The source
must already be staged. Do not put passwords in job names, command-line arguments
or logs; do not enable shell tracing. A corresponding finite ingest job can replace
the final `exec` with the sample ingestion command above and requires a reachable
persistent service. It must not start OpenSearch inside the Slurm job. Keep build
manifests on storage appropriate for retry/recovery, and do not assume scratch or
local files survive allocation end. Avoid arrays racing alias publication.

## Portability and repository audit

Phase 5B inspected every tracked file for size and credential patterns, and
reviewed executable sources/config for local paths. Findings:

- No tracked file exceeded 1 MiB; the largest was a 56,271-byte synthetic fixture.
  RadioTalk sources/samples, outputs, caches, environments and secrets stay ignored.
- No private-key, AWS-key or literal password/API-token pattern was found in tracked
  content. This is a bounded audit, not a claim that regex scanning proves absence
  of every possible secret. No credential values were printed by the audit.
- The old README's user-specific `/Users/...`/Codex-interpreter bootstrap was replaced
  with `python3.12`. Historical phase reports retain observed paths as evidence.
- Mac-only `/opt/homebrew` defaults and `Library/...` state/temp locations remain
  deliberately confined to the optional Mac lifecycle helper; overrides are
  documented. Search and UI source were not edited for this cleanup.
- Mapping/schema/policy paths depend on a full checkout; deploy it and set the
  service working directory rather than pretending a standalone wheel is enough.
- Alias/endpoint migration must use deployment-specific work directories. No
  migration or new ingestion was silently performed to demonstrate documentation.

Validation in this phase covers profile generation, existing CLI `--help`, shell
syntax, links/paths and the complete Mac test suite: **332 passed**, including
real-sample, live-backend and Streamlit integration tests. Linux service, systemd and
HPC examples require site administrator review and were not deployed. Official
policies/artifact availability were checked on 2026-11-06; confirm them before use.

## Phase 6 installation and reuse verification

The [independent audit](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase6.md) installed this lock and editable UI package in a
fresh Python 3.12 environment on the existing Mac, passed `pip check`, and ran all
346 tests successfully. It reused the installed native engine; Linux/HPC and fresh
engine installation remain unverified. Completed-build reuse now also checks the
recorded index UUIDs, completed-build write blocks, and failed count shards before
republishing. Recreated indexes with copied metadata are not the original build;
restore/rebuild deliberately rather than editing a manifest to bypass the checks.
