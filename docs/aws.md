# Run RadioTalk yourself on AWS EC2

Prepared 3 December 2026. This is a **private, single-user, one-month experiment**
runbook. No AWS resources have been provisioned or charged by the agent. No Linux
installation or AWS benchmark is claimed. The earlier local October build was
interrupted and remains incomplete; its partial counts are not final measurements.
The user requested a handoff instead of further local experiments.

## 1. What to buy, and what not to buy

Start with **one On-Demand EC2 `r7i.xlarge`**, **Ubuntu Server 24.04 LTS x86_64**, and
**one encrypted 300 GiB gp3 root EBS volume** at its included **3,000 IOPS / 125 MiB/s**.
Use an official Canonical image, not a paid Marketplace software bundle. This is a
starting capacity allowance for one month, its staging and merge workspace, not a
measured AWS minimum. One large root volume avoids separate mounting/formatting
steps; everything persists when the instance is stopped. It remains billable.

`r7i.xlarge` has **4 vCPUs and 32 GiB RAM**. Use an **8 GiB OpenSearch heap**, leaving
RAM for Python, the OS and filesystem cache. Choose `r7i.2xlarge` (8 vCPUs, 64 GiB)
only if measured CPU/memory pressure or later service needs justify it; more CPUs
do not guarantee faster single-writer ingestion. These specifications are from
[AWS's R7i table](https://aws.amazon.com/ec2/instance-types/r7i/).

Use London (`eu-west-2`) for a straightforward UK deployment, subject to university
policy. Compare the launch-screen price against an allowed cheaper region before
launching; London is not claimed to be the cheapest. Keep all resources in the same
region. On-Demand avoids long commitments. Avoid burstable T instances for a long
CPU/I/O job and avoid Spot for the initial run: a lost job can require substantial
reprocessing, because ingestion does not checkpoint each bulk batch for resumption.
Do not buy a GPU, Reserved Instance or Savings Plan for this experiment.

You need these software/data components, all on that EC2 instance:

| Component | Purpose | Separate AWS service? |
|---|---|---|
| OpenSearch **3.7.0**, Lucene **10.4.0** | Persistent snippet and context search indexes | **No**: install the native tarball on EC2 |
| SQLite | Temporary on-disk ordering during ingestion | **No**: Python includes it; the pipeline creates the file |
| Python 3.12 + repository dependencies | Download, ingest, exact counting, benchmarks | No |
| Streamlit | Browser interface | No; serve it privately through SSH |
| EBS gp3 | Source, staging, index and results storage | Yes, the attached disk |
| Optional backup storage | Retained snapshots/results | Optional, separately charged |

Do **not** create RDS, DynamoDB, Amazon OpenSearch Service/Serverless, Redis, EKS,
an ALB or a NAT Gateway for this recipe. The application already has its database
and needs the exact engine version. A managed OpenSearch endpoint is a separate
integration decision, including version and authentication compatibility; it is
not a drop-in step in this guide. No OpenSearch Dashboards installation is needed.

## 2. Understand the bill before launching

Set an AWS Budget alert (for example $10 and $25 actual spend) and a project cost
allocation tag. Alerts are delayed notifications, **not a spending cap**. Record
the region-specific Linux On-Demand hourly rate shown at launch. Do not assume a
free-tier allowance covers this instance.

Let `H` be running hours, `P` the hourly EC2 price and `G` the gp3 price per GiB-month:

```
Approximate cost = H × P + H × $0.005
                 + 300 × G × fraction_of_month_disk_exists
                 + snapshots + extra storage performance + applicable data transfer/tax
```

For arithmetic only, **if** your selected instance costs $0.30/hour and storage
costs $0.10/GiB-month, ten hours with the disk retained for a whole month cost about
**$33.05**, before extras. Ten hours followed by deletion of all unneeded storage
would instead incur only the prorated disk charge (about $0.42 for a 30-day month),
for about **$3.47** total. A continuously running 730-hour month at those assumed
rates costs about **$252.65**. These are examples, **not current London quotes or
runtime predictions**. Confirm your actual prices in the console/calculator.

AWS lists gp3's included 3,000 IOPS and 125 MiB/s; extra provisioned performance
costs more. Public IPv4 costs $0.005/hour. EBS is charged while allocated, even when
EC2 is stopped. [EC2 pricing](https://aws.amazon.com/ec2/pricing/on-demand/),
[gp3](https://aws.amazon.com/ebs/general-purpose/),
[EBS pricing](https://aws.amazon.com/ebs/pricing/),
[IPv4 pricing](https://aws.amazon.com/vpc/pricing/).

## 3. Launch and connect

In AWS Console → EC2 → Launch instance:

1. Name/tag it `radiotalk-october`.
2. Select the official Ubuntu 24.04 LTS **64-bit x86** AMI.
3. Choose `r7i.xlarge`, On-Demand, one instance.
4. Create/download an SSH key pair, e.g. `radiotalk.pem`; store it only on your Mac.
5. Use a public subnet with an Internet Gateway route (the default VPC normally
   provides this). Enable an automatically assigned public IPv4 address. Do not
   create a NAT Gateway or allocate an Elastic IP just for this run.
6. Create a security group allowing **TCP 22 from “My IP” only**. No inbound 9200,
   9300 or 8501; no all-world SSH rule. Outbound access is needed for package and
   source downloads. If your IP changes, update only that SSH source rule.
7. Set the root volume to **300 GiB, gp3, encrypted**, baseline IOPS/throughput.
   Review “Delete on termination”: leaving it enabled is simple and avoids orphan
   disk bills, but terminating then deletes your local data. Stop to retain data.
8. Require IMDSv2. No AWS access key or instance IAM role is required for public
   RadioTalk downloads. Do not put personal AWS keys on the instance.
9. Review the estimated cost, then launch. Note its public IP and instance ID.

On your **Mac**, replace the key path and `EC2_PUBLIC_IP`:

```sh
chmod 400 ~/Downloads/radiotalk.pem
ssh -i ~/Downloads/radiotalk.pem ubuntu@EC2_PUBLIC_IP
```

Check the displayed SSH host fingerprint through your normal trusted AWS access
process. After a stop/start the automatically assigned public IP usually changes.
[EC2 stop/start behaviour](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/how-ec2-instance-stop-start-works.html).

## 4. Copy this repository

On **EC2**:

```sh
sudo apt-get update
sudo apt-get install -y python3.12 python3.12-venv git curl gnupg ca-certificates tmux
```

If the handoff commit is available on your Git remote, clone that remote and check
out that commit. A local commit is not automatically pushed to GitHub. If you have
not pushed it, the simplest route is this **Mac** command, copying the actual folder:

```sh
rsync -av \
  --exclude='.git' --exclude='data/' --exclude='.venv/' \
  --exclude='.env' --exclude='.local/' --exclude='__pycache__/' \
  --exclude='.pytest_cache/' --exclude='.codex/' --exclude='.agents/' --exclude='.aws/' \
  -e "ssh -i $HOME/Downloads/radiotalk.pem" \
  /Users/er26343/Documents/radio_topic_analysis/ \
  ubuntu@EC2_PUBLIC_IP:/home/ubuntu/radio_topic_analysis/
```

This copies source/config/docs, including the new scripts, but not the large local
build, Mac environments, credentials or indexes. For Git-based provenance use a
real clone of the committed version. An rsync copy without `.git` still runs, but
its recorded Git commit may be unavailable; record the handoff commit separately.
Do not copy a live OpenSearch data directory between Mac and Linux.

On **EC2**, all subsequent project commands run from this directory:

```sh
cd ~/radio_topic_analysis
python3.12 -m venv .venv
.venv/bin/python -m pip install pip==26.0.1
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e '.[ui]'
.venv/bin/python -m pip check
```

Do not copy the Mac `.venv`. No LLM/API subscription is used for transcript processing.

## 5. Install the pinned OpenSearch engine

On **EC2**, use a Bash shell and run this block. It downloads software only, not
any transcript month. The tarball includes Java; do not install a random JDK.

```bash
set -e
mkdir -p ~/opt/downloads
cd ~/opt/downloads
os_bundle=opensearch-3.7.0-linux-x64.tar.gz
os_base=https://artifacts.opensearch.org/releases/bundle/opensearch/3.7.0
curl -fLo "$os_bundle" "$os_base/$os_bundle"
curl -fLo "$os_bundle.sig" "$os_base/$os_bundle.sig"
curl -fLo opensearch-release.pgp https://artifacts.opensearch.org/publickeys/opensearch-release.pgp
gpg --import opensearch-release.pgp
gpg --with-colons --fingerprint A8B2D9E04CD51FEF6AA2DB53BA81D99981191457
gpg --verify "$os_bundle.sig" "$os_bundle"
test ! -e "$HOME/opt/opensearch-3.7.0"
tar -xzf "$os_bundle" -C "$HOME/opt"
```

Require a valid signature from fingerprint
`A8B2D9E04CD51FEF6AA2DB53BA81D99981191457`, the official 3.x release key.
Stop on a failed verification or unavailable pinned artifact; do not change the
engine pin just to get installation working.
[Official signature verification](https://opensearch.org/verify-signatures/).

Configure the Linux mapping limit; leave larger existing values intact:

```sh
if [ "$(sysctl -n vm.max_map_count)" -lt 262144 ]; then
  echo 'vm.max_map_count=262144' | sudo tee /etc/sysctl.d/99-radiotalk.conf
  sudo sysctl --system
fi
cd ~/radio_topic_analysis
.venv/bin/python -m radiotalk_processing.scripts.prepare_ec2 --os-home "$HOME/opt/opensearch-3.7.0" --heap-gib 8
```

This helper writes files to `.local/ec2/`, creates local state directories and
**does not install services or start ingestion**. Inspect the generated files.
Install them only on this fresh private installation:

```sh
cp "$HOME/opt/opensearch-3.7.0/config/opensearch.yml" "$HOME/opt/opensearch-3.7.0/config/opensearch.yml.original"
cp .local/ec2/opensearch.yml "$HOME/opt/opensearch-3.7.0/config/opensearch.yml"
sudo install -m 644 .local/ec2/radiotalk-opensearch.service /etc/systemd/system/
sudo install -m 644 .local/ec2/radiotalk-ui.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now radiotalk-opensearch
sudo systemctl status radiotalk-opensearch --no-pager
```

Allow startup time, then verify the exact engine through the real client:

```sh
.venv/bin/python - <<'PY'
from radiotalk.client import Client
print(Client.from_path('.local/ec2/opensearch.json').version()['version'])
PY
```

The services run as `ubuntu`, not root. The private OpenSearch node disables its
security plugin **only because it listens on 127.0.0.1 on your single-user host**.
Do not change its listener to `0.0.0.0`. The systemd file raises the file descriptor
limit. [Native Linux prerequisites](https://docs.opensearch.org/latest/install-and-configure/install-opensearch/tar/).

## 6. Obtain exactly one month

Choose **one** method. On EC2, download only October:

```sh
cd ~/radio_topic_analysis
.venv/bin/python -m radiotalk_processing.scripts.download --month 2018_10 --output data/2018_10.json.gz
```

Alternatively, copy your already downloaded file from the **Mac** (first create
`~/radio_topic_analysis/data` on EC2):

```sh
rsync -avP -e "ssh -i $HOME/Downloads/radiotalk.pem" \
  /Users/er26343/Documents/radio_topic_analysis/data/2018_10.json.gz \
  ubuntu@EC2_PUBLIC_IP:/home/ubuntu/radio_topic_analysis/data/
```

The runner checks its known SHA-256 before every stage. Expected compressed size:
**1,569,145,129 bytes**; source records: **19,780,229**. Do not download a monolithic
corpus or loop over the remaining months. The downloader refuses to overwrite an
existing completed archive and can resume a compatible partial download.

## 7. Run ingestion without losing it when SSH disconnects

On EC2:

```sh
cd ~/radio_topic_analysis
tmux new -s radiotalk
.venv/bin/python -m radiotalk_processing.experiments.run_month_experiment \
  --config .local/ec2/opensearch.json --input data/2018_10.json.gz \
  --run-dir data/aws-october --stage ingest
```

Detach with **Ctrl-B, then D**. Reconnect later with `tmux attach -t radiotalk`.
Disconnecting SSH does not stop tmux. **Stopping EC2 does stop the job**; wait until
it finishes. There is no claim about how many hours this hardware will take.

The existing pipeline creates both indexes and aliases automatically. Do not
manually create databases, index documents or context windows. It streams gzip,
uses SQLite on disk, writes bounded batches, validates counts, and publishes only
on success. One primary shard per index and zero replicas are retained for this
one-month experiment. A replica cannot provide redundancy on this single node.

Progress from another SSH session:

```sh
cd ~/radio_topic_analysis
tail -n 10 data/aws-october/ingest-process/stdout.log
df -h .
free -h
sudo journalctl -u radiotalk-opensearch -n 30 --no-pager
```

`process.json` contains final duration, return code and resource summary after
completion; `samples.jsonl` contains five-second RSS/CPU/JVM samples. Ingest
`build.json` contains counts, index bytes, staging bytes and throughput inputs.
The monitor is Linux/macOS compatible but assumes the local engine on port 9200;
it is not a remote managed-service monitor. Sampled peaks can miss brief spikes.

## 8. Verify, then benchmark in separate explicit stages

Run each command only after the previous one succeeds, in tmux. Do not run tests,
UI searches or other benchmarks concurrently when recording timings.

```sh
.venv/bin/python -m radiotalk_processing.experiments.run_month_experiment --config .local/ec2/opensearch.json --input data/2018_10.json.gz --run-dir data/aws-october --stage verify
.venv/bin/python -m radiotalk_processing.experiments.run_month_experiment --config .local/ec2/opensearch.json --input data/2018_10.json.gz --run-dir data/aws-october --stage documents
.venv/bin/python -m radiotalk_processing.experiments.run_month_experiment --config .local/ec2/opensearch.json --input data/2018_10.json.gz --run-dir data/aws-october --stage complete
.venv/bin/python -m radiotalk_processing.experiments.run_month_experiment --config .local/ec2/opensearch.json --input data/2018_10.json.gz --run-dir data/aws-october --stage ui
```

- `verify`: independent gzip EOF count, index count reconciliation, summed context
  membership, 495 evenly spaced original-record comparisons and immutable-build checks.
- `documents`: term, phrase, AND/OR/negation, prefix, station/date filter and absent
  queries; separate exact-hit and complete document-aggregation timings, three runs.
- `complete`: filtered, Boolean, phrase and broad-term analyses, two runs each.
  Actual occurrences are enumerated separately from matching documents. These can
  take much longer than a hit-count query; fewer displayed excerpts do not reduce
  exhaustive counting work.
- `ui`: Streamlit server-side rendering and cached-view switching timings using
  the real month backend. This is not browser paint/network latency.

Outputs stay under `data/aws-october/`. Preserve all JSON/log files, the input
checksum, profile and Git commit. `benchmark.json` retains each observation; no
cold-cache claim is made. These stages are separate so you can stop spending time
on additional benchmarks when you have enough evidence. The old
`finish_phase7_measurements.py` is a historical Mac-specific orchestration record;
**do not use it on EC2**. Use `run_month_experiment.py` instead.

For optional offline code tests, after timings finish:

```sh
env -u RADIOTALK_SAMPLE -u RADIOTALK_OPENSEARCH_TEST_CONFIG \
  -u RADIOTALK_REAL_ANALYSIS_CONFIG -u RADIOTALK_STREAMLIT_TEST_CONFIG \
  .venv/bin/python -m pytest -q
```

Live full-suite tests expect the separate development sample, not the month.
Do not point those development integration-test environment variables at October.

## 9. Open the UI privately

After successful ingestion, on **EC2**:

```sh
sudo systemctl start radiotalk-ui
sudo systemctl status radiotalk-ui --no-pager
```

On the **Mac**, keep this tunnel running in a terminal:

```sh
ssh -i ~/Downloads/radiotalk.pem -N \
  -L 8501:127.0.0.1:8501 ubuntu@EC2_PUBLIC_IP
```

Open **http://localhost:8501** on the Mac. Do not open EC2 port 8501 to the internet.
Select dates covering October (the released monthly file also has UTC boundary
spillover). Start with a narrow query such as `Trump`, station `KABC`, October 31
through November 1 exclusive, and an explicit count target `Trump`. Then try
`Trump AND border`. Record perceived submission delay separately from server
benchmark time. Switching displayed unit reuses the completed result.

The UI separates snippets, context windows and occurrences, includes context
retrieval and exports CSV/JSON. A single raw monthly input has null
`input_manifest_sha256`; the current saved-event binding schema cannot bind to
that null checksum. Use raw API/UI requests and their build provenance for this
experiment. ASR errors, release sampling, repeat captures and context-boundary
limitations remain; counts are not unique broadcasts or national audience measures.

## 10. Save results, stop charges, restart safely

Copy compact results to your **Mac** before removing anything (no source/index
copy is needed for the benchmark report):

```sh
rsync -av --include='*/' --include='*.json' --include='*.jsonl' --include='*.log' \
  --exclude='*' -e "ssh -i $HOME/Downloads/radiotalk.pem" \
  ubuntu@EC2_PUBLIC_IP:/home/ubuntu/radio_topic_analysis/data/aws-october/ \
  ~/Downloads/radiotalk-aws-results/
```

After all jobs finish, on EC2:

```sh
sudo systemctl stop radiotalk-ui
sudo systemctl stop radiotalk-opensearch
```

Then Console → EC2 → select your instance → **Stop instance**. Verify it reaches
**Stopped**. Compute billing stops, but the 300 GiB EBS disk remains billed.
Auto-assigned public IPv4 is released; Elastic IPs and snapshots, if you created
any, have their own charges. [AWS cost guidance](https://docs.aws.amazon.com/cost-management/latest/userguide/coh-stop-idle-resources.html).

To return: start the same instance, note its new public IP, reconnect, check the
OpenSearch service (enabled at boot), and start the UI. The EBS indexes persist;
**do not ingest again**. The UI is not enabled at boot in this recipe.

For a longer pause, after cleanly stopping OpenSearch, you can create an encrypted
EBS snapshot of the root volume in the console. A full stopped-volume snapshot
preserves this single machine's app/index/work files; test restoration before
relying on it. Snapshots cost money. For ongoing production use prefer supported
OpenSearch snapshots with a tested restore procedure. Do not treat a live file
copy as an application-consistent backup.

When finished permanently, export results and any needed backups, then terminate
the instance. Check **Volumes, Snapshots, Elastic IPs and any other resources you
created** in that region; delete/release only what you no longer need. Termination
with delete-on-termination removes this root disk and its only local index copy.
Stopping or detaching a disk alone does not eliminate storage charges.

## Failures and later scaling

A stage refuses to overwrite its measurement directory. Preserve failed logs.
An ingestion manifest with `failed` can be retried deliberately using the existing
`python -m radiotalk_processing.scripts.ingest ... --resume` command and the exact original config,
input, corpus ID and build directory. It rebuilds an unpublished attempt; it is
not a byte-offset continuation. A manifest left `running` after a killed process
requires diagnosis, not editing status to force a retry. Do not alter published
indexes or delete directories blindly. Use a separately named alias pair/work
namespace for an intentional fresh experiment, and account for extra disk space.

If storage fills, stop the writer safely and diagnose before retrying. EBS can be
expanded, but filesystem growth is a separate step; use AWS's instructions for
your actual partition/filesystem. Do not blindly run a formatting command. If CPU
or memory is insufficient, stop the instance and change its type; the EBS data
persists. Raising heap does not replace OS cache headroom. Increasing gp3 IOPS or
throughput adds recurring cost; measure first.

**Recommendation:** use the private `r7i.xlarge`/32 GiB/300 GiB gp3 setup for the
one-month trial and stop it when idle. A continuously available collaborative
service needs managed authentication/TLS, backup/restore, concurrency testing and
an agreed operating budget; this private SSH recipe is not that production service.
Do not ingest the remaining five months until the completed measurements have
been reviewed and that larger scope is explicitly approved.
