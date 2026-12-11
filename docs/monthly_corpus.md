# Search October 2018 through March 2019

Use the same EC2 instance and EBS volume that hold the completed October indexes.
Keep the October archives, build manifest, and profile at the paths used in the
[installation guide](../README.md), or pass the paths explicitly. Start
`radiotalk-opensearch` and check available disk space before starting. A
200 GiB disk sized for October alone is unlikely to hold the full collection.
Use the October build's measured index footprint and SQLite size to plan the
expansion. Allow for all six index pairs, the largest month's staging file,
the source archives, and enough free space for OpenSearch merges and watermarks.
This workflow needs staging for one month at a time when you use
`--reclaim-staging`.

Update the checkout on EC2 before starting. Use the same copy of the repository
that you used to build October:

```bash
cd ~/radio-news-analysis
git switch main
git pull --ff-only origin main
sudo systemctl start radiotalk-opensearch
tmux new -s radiotalk-months
```

Inside tmux, activate the environment and start the runner:

```bash
conda activate radio-news-analysis
python -u -m radiotalk_processing.scripts.run_monthly_corpus --reclaim-staging
```

The runner verifies October against its existing build and then processes
November, December, January, February, and March in order. For each month, it
uses the release inventory to check download metadata, streams and indexes the
archive, verifies both index counts and their context membership, and records
the build under `data/monthly-corpus/<month>/`. With `--reclaim-staging`, it
removes each later month's temporary SQLite file after verification. It keeps
the compressed archives, manifests, and October staging.

The runner checks free space before each unfinished month and stops below
`--min-free-gib` (default 100 GiB). This is a planning threshold, so monitor disk
space during a build too. The free-space check covers the run directory and
assumes archives and the OpenSearch data directory share the EBS filesystem as
in the EC2 guide. If you keep them on separate volumes, check each independently.
One writer at a time limits disk and merge contention. OpenSearch handles work
on its own threads, including searches across the monthly shards.

The runner prints a heading such as `[2/6] November 2018 (2018_11)` before
starting work on that month, followed by download, indexing and verification
messages as applicable. October counts as month one because it is verified and
reused. Detach with **Ctrl-B, D** and reattach with
`tmux attach -t radiotalk-months`. On failure, inspect the error and the affected month’s
`build.json` and `quarantine.jsonl` if present. Rerunning the command rechecks
completed months and starts with the first unfinished month. For an interrupted
unpublished build, use the same command with `--resume` after investigating the
failure. It retries that exact build from the beginning of its month, using the
same checkout, paths and settings. Downloads can resume a compatible partial
transfer. Do not start multiple runners for the same index namespace.

## Use the combined profile

Completion writes `.local/ec2/october-march.json` atomically. It lists each
month's physical indexes and UUIDs. OpenSearch queries those indexes together,
so existing October data is reused without copying records or merging files.
Boolean and phrase queries, metadata filters, exact occurrence counts, context
retrieval and exports use the same API across month boundaries. Context windows
stay inside their original monthly source object. Date filters use actual UTC
timestamps with an inclusive start and exclusive end. A filename is not a UTC
boundary. The suggested interval for the October–March calendar period ends at
`2019-04-01T00:00:00Z`.

To point the installed UI service at the new profile, run these commands from
your **EC2 checkout**. This creates a dedicated systemd override and restarts
the UI. Keep using your existing SSH tunnel.

```bash
sudo install -d -m 755 /etc/systemd/system/radiotalk-ui.service.d
printf '[Service]\nEnvironment="RADIOTALK_UI_CONFIG=%s/.local/ec2/october-march.json"\n' "$PWD" |
  sudo tee /etc/systemd/system/radiotalk-ui.service.d/10-monthly-corpus.conf >/dev/null
sudo systemctl daemon-reload
sudo systemctl restart radiotalk-ui
```

Check that the UI shows corpus `radiotalk-2018-10-to-2019-03-v1`. Try a narrow
date and station query that straddles a boundary before running broad exhaustive
queries. The CLI can also use the new profile directly:

```bash
mkdir -p data/results
python -m radiotalk_processing.scripts.analyze_query --config .local/ec2/october-march.json \
  --query 'Trump' --term Trump --callsign KABC \
  --start 2018-10-31T00:00:00Z --end 2018-11-02T00:00:00Z \
  --interval day --limit 1 --output data/results/oct-nov.json
```

October-only searches can still use `.local/ec2/opensearch.json`.

## Read an October UI benchmark failure

`--stage ui` runs a Streamlit test and is optional for using the frontend. An
initial JSON resource sample is expected. A nonzero exit is a failed benchmark.
Read the child process log for the actual failure:

```bash
tail -n 80 data/aws-october/ui-process/stdout.log
```

Older checkouts can fail with `AppTest script not found ... scripts/streamlit_app.py`.
The updated probe resolves the app from the repository root. If you want to retry
after updating the checkout or correcting another cause, preserve the failed run and use
a fresh output directory for the UI probe:

```bash
python -m radiotalk_processing.scripts.measure_process --output data/aws-october/ui-retry -- \
  python -m radiotalk_processing.experiments.probe_scale_ui --config .local/ec2/opensearch.json \
  --output data/aws-october/ui-retry/ui.json
```
