"""Measure an explicitly supplied local command; no corpus selection or ingestion logic.

Linux/macOS experiment harness: process RSS/CPU and OpenSearch JVM samples every five
seconds. Sampled maxima can miss short peaks; child build reports retain getrusage.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import os
import shutil
import statistics
import subprocess
import time
import urllib.request


def fetch(path):
    with urllib.request.urlopen('http://127.0.0.1:9200'+path, timeout=5) as response:
        return json.load(response)


def hardware_info():
    if platform.system() == "Darwin":
        return subprocess.check_output(["sysctl", "-n", "hw.memsize", "hw.physicalcpu", "hw.logicalcpu", "machdep.cpu.brand_string"], text=True).splitlines()
    return {"logical_cpus": os.cpu_count(), "machine": platform.machine(),
            "meminfo": Path("/proc/meminfo").read_text() if Path("/proc/meminfo").exists() else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:parser.error('Supply a command after --')
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output/'process.json').exists():parser.error('Use a fresh output directory')
    node = next(iter(fetch('/_nodes/process,jvm,os')['nodes'].values()))
    pid = node['process']['id']
    begin = time.perf_counter()
    samples = []
    with (args.output/'stdout.log').open('w') as log, (args.output/'samples.jsonl').open('w') as sample_log:
        child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        metadata = {'command':command, 'started_utc':datetime.now(timezone.utc).isoformat(),
                    'platform':platform.platform(), 'python':platform.python_version(),
                    'child_pid':child.pid, 'node_pid':pid, 'node_info':node,
                    'hardware':hardware_info(),
                    'disk_before':shutil.disk_usage('.')._asdict()}
        (args.output/'process.json').write_text(json.dumps(metadata,indent=2)+'\n')
        tick = 0
        while child.poll() is None:
            sample = {'elapsed_seconds':time.perf_counter()-begin,'disk_free_bytes':shutil.disk_usage('.').free}
            try:
                for label, process in [('child',child.pid),('node',pid)]:
                    values = subprocess.check_output(['ps','-o','rss=,%cpu=','-p',str(process)],text=True).split()
                    if values:sample[label+'_rss_bytes']=int(values[0])*1024;sample[label+'_cpu_percent']=float(values[1])
                stats = next(iter(fetch('/_nodes/stats/jvm')['nodes'].values()))['jvm']
                sample['heap_used_bytes']=stats['mem']['heap_used_in_bytes']
                sample['heap_max_bytes']=stats['mem']['heap_max_in_bytes']
                sample['gc']=stats['gc']
            except Exception as exc:sample['monitor_error']=str(exc)
            sample_log.write(json.dumps(sample)+'\n');sample_log.flush();samples.append(sample)
            if tick % 6 == 0:
                print(json.dumps(sample),flush=True)
            tick += 1
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:pass
        metadata.update(returncode=child.returncode, elapsed_seconds=time.perf_counter()-begin,
                        ended_utc=datetime.now(timezone.utc).isoformat(),disk_after=shutil.disk_usage('.')._asdict(),sample_count=len(samples))
        metadata['summary']={}
        for key in ['child_rss_bytes','node_rss_bytes','heap_used_bytes','child_cpu_percent','node_cpu_percent','disk_free_bytes']:
            values=[s[key] for s in samples if key in s]
            if values:metadata['summary'][key]={'min':min(values),'median':statistics.median(values),'max':max(values)}
        metadata['monitor_errors']=sum('monitor_error' in s for s in samples)
        (args.output/'process.json').write_text(json.dumps(metadata,indent=2)+'\n')
    raise SystemExit(child.returncode)


if __name__ == '__main__':main()
