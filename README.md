# RadioTalk research search

Search MIT RadioTalk transcripts with Boolean queries, phrases, metadata and date
filters, timelines, highlighted excerpts, surrounding context, and CSV/JSON exports.
Matching snippets, matching context windows, constituent snippets, and actual
word/phrase occurrences are separate measurements. Document frequency is not a
count of mentions.

This guide installs the application on a private AWS EC2 instance using **Ubuntu
Server 26.04 LTS**, **Miniconda**, and a **Python 3.12 environment named
`radio-news-analysis`**. The commands below use `~/radio-news-analysis` as the
checkout directory. Run commands on EC2 unless explicitly labelled **your Mac**.
Copy code blocks as written; do not append backslashes to every line.

## 1. Choose the AWS resources

| Setting | Recommended initial one-month setup |
|---|---|
| Region | London (`eu-west-2`), subject to institutional requirements |
| Instance | On-Demand **`r7i.xlarge`**, 4 vCPUs, **32 GiB RAM** |
| AMI | Official Canonical **Ubuntu Server 26.04 LTS, x86_64** |
| Disk | **200 GiB encrypted gp3 EBS**, included 3,000 IOPS / 125 MiB/s |
| OpenSearch heap | **8 GiB**, configured after installation |
| Search engine | **OpenSearch 3.7.0 / Lucene 10.4.0**, bundled Java |
| Python | **3.12**, installed using Miniconda |
| Index settings | One primary shard per index, zero replicas on this single node |
| Access | SSH from your IP; frontend through an SSH tunnel |

The 200 GiB disk is an initial allowance, not a measured minimum. Choose 300 GiB
for more working space. Disk capacity is separate from RAM: the heap is 8 GiB of
the instance's 32 GiB RAM, not another disk or separately charged resource. If you
choose `r7i.large` (2 vCPUs / 16 GiB RAM) to reduce hourly cost, use a **4 GiB heap**
and expect potentially slower processing. AWS hardware specifications are listed
in the [R7i table](https://aws.amazon.com/ec2/instance-types/r7i/).

Install OpenSearch and the Python app on the same machine. SQLite staging files
are created by the pipeline; Python includes SQLite. There is no separate RDS,
DynamoDB, managed OpenSearch, Redis, Docker, GPU, or OpenSearch Dashboards
requirement. OpenSearch's tarball includes Java. Keep active indexes and staging
on EBS, not EFS: OpenSearch recommends avoiding network filesystems for live node
storage. EFS is optional shared file storage, not a required database disk.
[Storage guidance](https://docs.opensearch.org/latest/install-and-configure/install-opensearch/index/#file-system-recommendations).

An AMI labelled Free Tier eligible does not make this entire configuration free.
Check your account's eligible instance types, credit balance and storage charges.
[Free Tier rules](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-free-tier-usage.html).

### Budget and storage costs

For occasional single-user use, start with a **$50/month operating budget** and
alerts at $25, $40 and $50. Alerts do not impose a hard spending cap. As an
illustration, at approximately $0.311/hour for the instance, $0.005/hour for public
IPv4 and $0.0928/GiB-month for London gp3, retaining 200 GiB and running 40 hours
costs about $31/month; 80 hours about $44; continuous 730-hour operation about $249.
These are approximate planning figures, excluding tax, backups and applicable
transfer fees. Confirm current regional prices in the console before launch.
[EC2 pricing](https://aws.amazon.com/ec2/pricing/on-demand/),
[EBS pricing](https://aws.amazon.com/ebs/pricing/),
[IPv4 pricing](https://aws.amazon.com/vpc/pricing/).

Standard gp3 charges for allocated capacity even when some is empty. Stopping EC2
ends compute charges but retains the billed disk. One month of source data does
not require one month of server runtime. Avoid Spot for the initial ingestion:
interruption can require substantial reprocessing. No long-term reservation is
needed for this experiment.

## 2. Launch EC2 and configure its security group

In the EC2 launch wizard, choose the settings above, create/download a key pair
(e.g. `radiotalk.pem`), and choose a public subnet with an Internet Gateway route.
Enable **Auto-assign public IP**. A default VPC normally provides a suitable public
subnet. No NAT Gateway or Elastic IP is needed for this private setup.

Create a security group named `radiotalk-private`:

| Direction | Type | Protocol / port | Source or destination |
|---|---|---|---|
| Inbound | SSH | TCP **22** | **My IP**, your public IPv4 address with `/32` |
| Outbound | All traffic | All | **`0.0.0.0/0`** (default) |

Leave the launch wizard's “Allow HTTP” and “Allow HTTPS” boxes unchecked. Do not
open inbound ports 8501 (frontend), 9200/9300 (OpenSearch), or 8888 (Jupyter).
Frontend searches use the SSH tunnel described below. Keep SSH restricted to your
IP rather than Anywhere. If you change networks or VPN settings, update that rule.
[AWS security-group guidance](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/creating-security-group.html).

Require IMDSv2. No AWS credentials or instance IAM role are needed for downloading
the public RadioTalk archive. Keep the private SSH key on your Mac. Review the
root disk's **Delete on termination** setting: stopping retains the disk, whereas
terminating can delete it. Tag the instance for cost tracking and note its ID.

On **your Mac**, replace `EC2_PUBLIC_IP` with the instance's address:

```bash
chmod 400 ~/Downloads/radiotalk.pem
ssh -i ~/Downloads/radiotalk.pem ubuntu@EC2_PUBLIC_IP
```

Verify the SSH host fingerprint through your trusted AWS access process. The
remaining installation steps run in this EC2 terminal as `ubuntu`, not root.

## 3. Install utilities and obtain the repository

```bash
sudo apt-get update
sudo apt-get install -y git curl ca-certificates gnupg tar tmux procps
```

Clone your repository, replacing `YOUR_REPOSITORY_URL` with its actual URL:

```bash
git clone YOUR_REPOSITORY_URL "$HOME/radio-news-analysis"
cd ~/radio-news-analysis
```

If you already cloned/copied the repository, skip cloning and enter its directory.
Keep a complete checkout: the application reads policies, mappings and schemas
from it. A clone is preferable for recording Git provenance.

Alternatively, copy the existing folder from **your Mac**, excluding machine-local
environments, data and credentials:

```bash
rsync -av \
  --exclude='.git' --exclude='data/' --exclude='.venv/' \
  --exclude='.env' --exclude='.local/' --exclude='__pycache__/' \
  --exclude='.pytest_cache/' --exclude='.codex/' --exclude='.agents/' --exclude='.aws/' \
  -e "ssh -i $HOME/Downloads/radiotalk.pem" \
  /path/to/your/radio_topic_analysis/ \
  ubuntu@EC2_PUBLIC_IP:/home/ubuntu/radio-news-analysis/
```

Replace the local source path. A copy without `.git` runs, but cannot record the
original Git commit automatically. Do not copy Mac virtual environments or live
OpenSearch data directories to Linux.

## 4. Install Miniconda and Python 3.12

Skip the Miniconda installer if Conda is already installed. This pinned Linux x86
installer and SHA-256 are from the [official Miniconda archive](https://repo.anaconda.com/miniconda/).
It matches the recommended x86 EC2 image. The base interpreter version does not
control the project environment's Python version.

```bash
(
set -e
test "$(uname -m)" = x86_64
mkdir -p "$HOME/opt/downloads"
cd "$HOME/opt/downloads"
installer=Miniconda3-py312_26.9.4-1-Linux-x86_64.sh
curl -fLo "$installer" "https://repo.anaconda.com/miniconda/$installer"
echo "166b7a31c8526e558857a905735734836e5b7163fae86d0c377e0997171bd467  $installer" | sha256sum -c -
bash "$installer"
)
```

Follow the interactive installer, review its terms and use the default
`~/miniconda3` installation location. Then initialise Conda in this shell:

```bash
source "$HOME/miniconda3/etc/profile.d/conda.sh"
conda init bash
conda create -n radio-news-analysis python=3.12 -y
conda activate radio-news-analysis
python --version
```

If Conda requests channel terms acceptance, review and follow its prompt. If you
already created `radio-news-analysis`, just activate it. New SSH sessions may need
`source "$HOME/miniconda3/etc/profile.d/conda.sh"` before activation.

Install the project into that environment:

```bash
cd ~/radio-news-analysis
python -m pip install pip==26.0.1
python -m pip install -r requirements-dev.lock
python -m pip install --no-build-isolation --no-deps -e '.[ui]'
python -m pip check
```

Expect Python **3.12.x** and “No broken requirements found.” These commands install
Streamlit and the Python dependencies. Do not create a second `.venv` or substitute
Ubuntu's system Python. If using ARM/Graviton instead, use the official Linux
`aarch64` Miniconda installer and its matching published checksum, not this x86 one.

## 5. Download, verify and extract OpenSearch

The project pins **3.7.0**, rather than whatever release is currently newest.
The following block selects the correct Linux CPU architecture automatically:

```bash
(
set -e
case "$(uname -m)" in
  x86_64) os_arch=x64 ;;
  aarch64) os_arch=arm64 ;;
  *) echo 'Unsupported CPU architecture'; exit 1 ;;
esac
mkdir -p "$HOME/opt/downloads"
cd "$HOME/opt/downloads"
os_bundle="opensearch-3.7.0-linux-${os_arch}.tar.gz"
os_base=https://artifacts.opensearch.org/releases/bundle/opensearch/3.7.0
curl -fLo "$os_bundle" "$os_base/$os_bundle"
curl -fLo "$os_bundle.sig" "$os_base/$os_bundle.sig"
curl -fLo opensearch-release.pgp https://artifacts.opensearch.org/publickeys/opensearch-release.pgp
gpg --import opensearch-release.pgp
gpg --fingerprint A8B2D9E04CD51FEF6AA2DB53BA81D99981191457
gpg --verify "$os_bundle.sig" "$os_bundle"
)
```

Require “Good signature” and the primary key fingerprint
`A8B2 D9E0 4CD5 1FEF 6AA2 DB53 BA81 D999 8119 1457`.
The warning that the key is not certified with a trusted signature is about your
local GPG trust configuration, not a failed artifact signature; compare the
fingerprint with the [official verification instructions](https://opensearch.org/verify-signatures/).
Stop on a bad signature or download error.

After successful verification, extract:

```bash
(
set -e
case "$(uname -m)" in
  x86_64) os_arch=x64 ;;
  aarch64) os_arch=arm64 ;;
  *) exit 1 ;;
esac
test ! -e "$HOME/opt/opensearch-3.7.0"
tar -xzf "$HOME/opt/downloads/opensearch-3.7.0-linux-${os_arch}.tar.gz" -C "$HOME/opt"
)
```

The extraction refuses an existing installation directory. It can show no output
while working; wait for the prompt to return. Do not run the bundled demo security
installer. The private configuration below supplies the intended settings.

## 6. Configure heap and install services

Raise the Linux memory-mapping limit only if it is below the required value:

```bash
if [ "$(sysctl -n vm.max_map_count)" -lt 262144 ]; then
  echo 'vm.max_map_count=262144' | sudo tee /etc/sysctl.d/99-radiotalk.conf
  sudo sysctl --system
fi
cd ~/radio-news-analysis
conda activate radio-news-analysis
python -m scripts.prepare_ec2 \
  --os-home "$HOME/opt/opensearch-3.7.0" \
  --heap-gib 8
```

For 16 GiB RAM, use `--heap-gib 4`. The helper creates `.local/ec2/` and refuses to
replace an existing directory; do not delete existing configuration to bypass
that protection. It does not start a service or ingest data.

The generated OpenSearch service uses `-Xms8g -Xmx8g` for an 8 GiB heap. The
remaining RAM is needed by Python, the OS and filesystem cache. Both the engine
and frontend listen only on loopback. The Security plugin is disabled solely for
this private single-user host; do not expose this configuration to a network.

Adjust the generated UI service to use the active **Conda interpreter** instead of
the helper's default `.venv` path:

```bash
python - <<'PY'
from pathlib import Path
import sys

assert sys.version_info[:2] == (3, 12), 'Activate the Python 3.12 environment'
repo = Path.cwd()
service = repo / '.local/ec2/radiotalk-ui.service'
text = service.read_text()
text = text.replace(
    f'ExecStart={repo}/.venv/bin/python ',
    f'ExecStart={sys.executable} ',
)
service.write_text(text)
print('Frontend Python:', sys.executable)
PY
```

Inspect the generated files, then install them on this fresh node:

```bash
(
set -e
cp -n "$HOME/opt/opensearch-3.7.0/config/opensearch.yml" \
  "$HOME/opt/opensearch-3.7.0/config/opensearch.yml.original"
cp .local/ec2/opensearch.yml "$HOME/opt/opensearch-3.7.0/config/opensearch.yml"
sudo install -m 644 .local/ec2/radiotalk-opensearch.service /etc/systemd/system/
sudo install -m 644 .local/ec2/radiotalk-ui.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now radiotalk-opensearch
)
sudo systemctl status radiotalk-opensearch --no-pager
```

The service runs as your unprivileged user and sets its file-descriptor limit.
Allow startup time, then check through the project client:

```bash
python - <<'PY'
from radiotalk.client import Client
print(Client.from_path('.local/ec2/opensearch.json').version()['version'])
PY
```

Expect OpenSearch **3.7.0** and Lucene **10.4.0**. If startup fails:

```bash
sudo journalctl -u radiotalk-opensearch -n 80 --no-pager
```

Keep the UI stopped until ingestion publishes the indexes. The Python API is a
library, not an additional HTTP backend server. Installation of all required
software is now complete.

## 7. Download October and ingest it

Download **only October 2018**, unless its verified archive is already present:

```bash
python -m scripts.download --month 2018_10 --output data/2018_10.json.gz
```

The archive is **1,569,145,129 compressed bytes**, containing **19,780,229 source
records** (about 19.8 million snippets). Downloading and indexing are separate
operations. The downloader refuses an existing completed file and supports
compatible interrupted downloads. You can instead transfer your existing archive
into `data/2018_10.json.gz`; the runner checks its SHA-256. It accepts only October,
not a monolithic corpus or the other months.

Use tmux so an SSH disconnection does not kill the job:

```bash
tmux new -s radiotalk
```

Inside tmux:

```bash
source "$HOME/miniconda3/etc/profile.d/conda.sh"
conda activate radio-news-analysis
cd ~/radio-news-analysis
python -m scripts.run_month_experiment \
  --config .local/ec2/opensearch.json \
  --input data/2018_10.json.gz \
  --run-dir data/aws-october \
  --stage ingest
```

Detach with **Ctrl-B, then D**. Reconnect with `tmux attach -t radiotalk`.
Stopping EC2 still stops the job: **wait for successful ingestion before stopping
the instance**. Run only one ingestion writer for this alias pair.

The pipeline streams the archive, validates records, orders them in disk-backed
SQLite, constructs context windows and bulk-indexes both populations. It creates
physical indexes and publishes the two aliases automatically after validation;
there is no separate database/index creation command.

### Monitor progress and recognise completion

In a second SSH session:

```bash
cd ~/radio-news-analysis
tail -n 10 data/aws-october/ingest-process/stdout.log
df -h .
free -h
```

`Validated/staged 10,800,000 records` means about 55% of source records have passed
through the **preparation stage**, not 55% of total runtime. Bulk indexing follows
and can take longer. Context documents are additional outputs, so the total number
of indexed documents exceeds 19.8 million.

The JSON printed in the running terminal contains resource measurements. Python
CPU near 100% means roughly one busy core, not all four cores saturated. Heap
`max` should be 8,589,934,592 bytes for 8 GiB. Declining disk free space is expected
as staging/index files grow; keep monitoring available space. These observations
alone do not certify successful completion.

Budget several hours for ingestion. A rough **3–6 hour allowance** on `r7i.xlarge`
is not a measured AWS guarantee; storage, merges and competing workloads affect
it. Verification and query benchmarks take additional time. After the command
returns, check:

```bash
python - <<'PY'
import json
from pathlib import Path
root = Path('data/aws-october')
process = json.loads((root/'ingest-process/process.json').read_text())
print('Ingest return code:', process.get('returncode'))
for path in (root/'builds').glob('*/build.json'):
    build = json.loads(path.read_text())
    print(path, build['status'], build.get('indexed_snippets'), build.get('indexed_contexts'))
PY
```

Require return code **0** and build status **`complete`**. Do not treat a leftover
`running` manifest as success after a killed job. Failed-stage logs must be retained;
the runner refuses to overwrite measurements. The lower-level `scripts.ingest
--resume` is for an exact failed unpublished build and rebuilds it, rather than
continuing from the last record. Diagnose interrupted builds before retrying.

## 8. Verify the month and optionally benchmark

After a successful ingest, independently verify source counts, summed context
membership and sampled original-record provenance:

```bash
python -m scripts.run_month_experiment \
  --config .local/ec2/opensearch.json --input data/2018_10.json.gz \
  --run-dir data/aws-october --stage verify
```

Optional measurements, run sequentially when no other searches are active:

```bash
python -m scripts.run_month_experiment --config .local/ec2/opensearch.json --input data/2018_10.json.gz --run-dir data/aws-october --stage documents
python -m scripts.run_month_experiment --config .local/ec2/opensearch.json --input data/2018_10.json.gz --run-dir data/aws-october --stage complete
python -m scripts.run_month_experiment --config .local/ec2/opensearch.json --input data/2018_10.json.gz --run-dir data/aws-october --stage ui
```

`documents` times exact search and document aggregations. `complete` also counts
actual occurrences over all matching populations; broad queries can take much
longer. `ui` measures server-side Streamlit execution and cached view changes,
not browser/network latency. Results, logs and sampled resource data stay under
`data/aws-october/`. Preserve the profile, build manifest and Git revision too.

## 9. Use the frontend and Python API

On **EC2**, after successful ingestion:

```bash
sudo systemctl start radiotalk-ui
sudo systemctl status radiotalk-ui --no-pager
```

On **your Mac**, keep this tunnel open:

```bash
ssh -i ~/Downloads/radiotalk.pem -N \
  -L 8501:127.0.0.1:8501 ubuntu@EC2_PUBLIC_IP
```

Open **http://localhost:8501** in your Mac's browser. Searches run on EC2; the
security group still needs only SSH from your IP. Start with `Trump`, count target
`Trump`, station `KABC`, and UTC dates October 31 through November 1 exclusive.
Then try `Trump AND border` with explicit targets `Trump` and `border`. The monthly
release file has UTC boundary spillover, so its filename is not a strict UTC filter.

View results, expand context and export CSV/JSON normally. Switching the displayed
unit reuses the completed result. Aggregate exports cover the complete measured
population; transcript exports contain only the labelled returned excerpts.
A public collaborative website needs separate HTTPS/authentication configuration;
do not expose the private Streamlit/OpenSearch ports to provide shared access.

For a CLI analysis in the activated Conda environment:

```bash
mkdir -p data/results
python -m scripts.analyze_query --config .local/ec2/opensearch.json \
  --query 'Trump AND border' --term Trump --term border --limit 1 \
  --output data/results/analysis.json
```

The programmatic entry point is `RadioTalkSearch`. Explicit targets define word/
phrase occurrence counts; an arbitrary Boolean expression has no single mention
count. Raw monthly inputs lack the manifest checksum required by the current
saved-event binding schema, so use raw API/UI requests and their immutable build
provenance for this single-file month. See [API documentation](docs/phase4.md),
[interface guide](docs/phase5a.md) and [search semantics](docs/search_semantics.md).

## 10. Stop and restart without re-ingesting

After ingestion and any analysis jobs finish successfully, stop the services:

```bash
sudo systemctl stop radiotalk-ui
sudo systemctl stop radiotalk-opensearch
```

Then choose **Stop instance** in AWS and confirm **Stopped**. Your EBS files and
completed indexes remain; disk charges continue. Termination is different and can
delete the disk. If you stop mid-ingestion, surviving files are not a guarantee of
record-by-record resumption. tmux survives disconnection, not instance shutdown.

To resume research:

1. Start the **same instance** and note its current public IP, which may change.
2. Reconnect via SSH. OpenSearch starts automatically because its service is enabled.
3. Check `sudo systemctl status radiotalk-opensearch --no-pager`.
4. Run `sudo systemctl start radiotalk-ui` and reopen the Mac SSH tunnel.
5. Search the existing indexes. **Do not run ingestion again.**

Allow a few minutes for instance startup and index recovery as a planning estimate;
restart time has not been benchmarked for this deployment. Early searches can be
slower while caches warm. [AWS stop/start behaviour](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/how-ec2-instance-stop-start-works.html).

Before permanently terminating, copy results off EC2 and retain any required
backup. Supported OpenSearch snapshots or a cleanly stopped EBS volume snapshot
need a tested restoration procedure; a live directory copy is not a database
backup. Snapshots cost money too. Review remaining volumes, snapshots and any
Elastic IPs after cleanup. Never delete your only index/source copy inadvertently.

## October–March search

After validating October on EC2, the [monthly corpus guide](docs/monthly_corpus.md)
explains the single command to download and verify subsequent months in sequence
and switch the frontend to the combined search profile.

## Tests and further documentation

Offline tests in the activated Conda environment:

```bash
env -u RADIOTALK_SAMPLE -u RADIOTALK_OPENSEARCH_TEST_CONFIG \
  -u RADIOTALK_REAL_ANALYSIS_CONFIG -u RADIOTALK_STREAMLIT_TEST_CONFIG \
  python -m pytest -q
```

Live integration tests require the separate approved development sample and its
own writable test profile. Do not point the development test environment variables
at the month indexes; those tests expect development-specific counts. See
[deployment documentation](docs/deployment.md) for the sample workflow.

Read [AGENTS.md](AGENTS.md) before changing the code. [Architecture](docs/architecture.md),
[data notes](docs/data_notes.md) and [scaling/recovery](docs/scaling.md) describe
provenance, context construction and operational constraints. RadioTalk sampling,
ASR errors, repeat captures and context boundaries limit interpretation: these
counts are not nationally representative audience exposure or unique broadcasts.
All sources, indexes, staging files, environments and credentials remain outside Git.

## Batch context searches from YAML

On EC2, activate the project environment and run these commands from the checkout.
The default profile is the published six-month collection at
`.local/ec2/october-march.json`. OpenSearch must be running.

```bash
conda activate radio-news-analysis
cd ~/radio-news-analysis
python -m pip install --no-build-isolation -e '.[batch]'
python -m scripts.run_context_queries examples/context_queries/*.yaml
```

Copy either example and edit its four fields. Quote both dates. Use uppercase
Boolean operators, parentheses for grouping and double quotes for phrases.
Each file runs as one context query. All member snippet starts must fall on or
after the UTC start date and before the UTC end date. Terms can match across
snippets in a context.

The runner writes `analysis-output/<title>/` after the complete query succeeds.
Each folder contains the original YAML, `contexts.csv` (one full transcript row
per matching context, with physical index, source hash, ordered snippet IDs and
source lines), `daily.csv`, `snippets.png` and `minutes.png`. Both timelines
include zero-match days. They count all constituent snippets and sum their
individual recorded durations, including a snippet's full duration on its UTC
start day. Gaps contribute zero minutes. These figures measure sampled
transcript coverage in selected contexts. They do not measure keyword mentions
or time spent speaking specifically about the topic.

Use `--config PATH` for another indexed profile or `--output-dir PATH` for a fresh
destination when repeating a title. Multiple YAML files run sequentially.

## Topic-coherent chunking pilot

The [chunking package](chunking/README.md) processes exported contexts using nested
Boolean selection and lexical or optional semantic relevance. Its reusable core
is independent of RadioTalk; `chunking/utils.py` preserves RadioTalk provenance.
It extracts unchanged source passages without a fixed length target, for later
comparison with news titles and optionally their first sentence. HTML reviews show
retained passages against original contexts. The original mission/Excel pipeline
is preserved as `chunking/legacy.py`.

New batch context exports additionally retain per-member offsets/times and context
policy metadata. Old exports remain readable with explicitly coarser provenance.
See the package README for input formats, local-vs-OpenSearch tokenizer differences,
reproduction commands, and the development-sample pilot's coverage limits.

To run the complete indexed workflow directly from the existing event YAML files:

```sh
python -m scripts.run_chunking_queries examples/context_queries/october_march/*.yaml \
  --config .local/ec2/october-march.json \
  --output-dir analysis-output/topic-chunks
```

Each event gets a context export, retrieval provenance, and
`chunks/chunks_flattened_boolean.csv` plus `chunks/chunks_full_boolean.csv`.
OpenSearch selects contexts; the chunker does not reject those contexts using a
second local Boolean gate. Both CSVs share IDs for identical passages. See the
[chunking workflow](chunking/README.md#yaml--opensearch-contexts--both-chunk-csvs)
for options, output metadata, small tests and re-chunking existing exports.
