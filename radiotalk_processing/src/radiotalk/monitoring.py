"""Measure an explicitly supplied local command; no corpus selection or ingestion logic.

Linux/macOS experiment harness: process RSS/CPU and OpenSearch JVM samples every five
seconds. Sampled maxima can miss short peaks; child build reports retain getrusage.
"""
import json
from pathlib import Path
import platform
import os
import subprocess
import urllib.request


def fetch(path):
    with urllib.request.urlopen('http://127.0.0.1:9200'+path, timeout=5) as response:
        return json.load(response)


def hardware_info():
    if platform.system() == "Darwin":
        return subprocess.check_output(["sysctl", "-n", "hw.memsize", "hw.physicalcpu", "hw.logicalcpu", "machdep.cpu.brand_string"], text=True).splitlines()
    return {"logical_cpus": os.cpu_count(), "machine": platform.machine(),
            "meminfo": Path("/proc/meminfo").read_text() if Path("/proc/meminfo").exists() else None}
