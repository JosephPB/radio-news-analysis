"""Lifecycle for the optional native development node. Application code only uses HTTP."""
import argparse
import json
import os
import plistlib
from pathlib import Path
import shutil
import signal
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("RADIOTALK_NODE_HOME", Path.home() / "Library/Application Support/RadioTalk/opensearch"))
URL = "http://127.0.0.1:9200"


def info():
    with urllib.request.urlopen(URL, timeout=2) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "status", "stop"])
    parser.add_argument("--home", type=Path, default=Path("/opt/homebrew/opt/opensearch/libexec"))
    parser.add_argument("--java-home", type=Path, default=Path("/opt/homebrew/opt/openjdk@25/libexec/openjdk.jdk/Contents/Home"))
    parser.add_argument("--heap", default="1g")
    args = parser.parse_args()
    pidfile = STATE / "opensearch.pid"
    if args.action == "status":
        print(json.dumps(info(), indent=2))
        return
    if args.action == "stop":
        data = info()
        if data.get("cluster_name") != "radiotalk-local" or not pidfile.exists():
            raise SystemExit("Refusing to stop a node not owned by this project")
        pid = int(pidfile.read_text())
        with urllib.request.urlopen(URL + "/_nodes/_local/process", timeout=5) as response:
            node = next(iter(json.load(response)["nodes"].values()))
        if node["process"]["id"] != pid:
            raise SystemExit("PID does not match the project node")
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/org.radiotalk.local"], check=True)
        print(f"Stopped project node {pid}; data remains in {STATE}")
        return
    try:
        existing = info()
    except OSError:
        existing = None
    if existing:
        if existing.get("cluster_name") != "radiotalk-local":
            raise SystemExit("Port 9200 is already owned by a different node")
        print("Project node is already running")
        return
    conf = STATE / "config"
    conf.mkdir(parents=True, exist_ok=True)
    for name in ("jvm.options", "log4j2.properties"):
        shutil.copyfile(args.home / "config" / name, conf / name)
    (STATE / "logs").mkdir(exist_ok=True)
    temporary = Path.home() / "Library/Caches/RadioTalk/tmp"
    temporary.mkdir(parents=True, exist_ok=True)
    text = f"""cluster.name: radiotalk-local
node.name: radiotalk-mac
network.host: 127.0.0.1
http.port: 9200
transport.port: 9300
discovery.type: single-node
path.data: {STATE / 'index_data'}
path.logs: {STATE / 'logs'}
action.auto_create_index: false
"""
    (conf / "opensearch.yml").write_text(text)
    env = dict(os.environ, OPENSEARCH_PATH_CONF=str(conf), OPENSEARCH_JAVA_HOME=str(args.java_home),
               OPENSEARCH_TMPDIR=str(temporary),
               OPENSEARCH_JAVA_OPTS=f"-Xms{args.heap} -Xmx{args.heap} -XX:ActiveProcessorCount=4")
    job = {"Label":"org.radiotalk.local", "ProgramArguments":[str(args.home / "bin/opensearch"), "-p", str(pidfile)],
           "WorkingDirectory":str(STATE), "EnvironmentVariables":{k:env[k] for k in ("OPENSEARCH_PATH_CONF","OPENSEARCH_JAVA_HOME","OPENSEARCH_TMPDIR","OPENSEARCH_JAVA_OPTS")},
           "StandardOutPath":str(STATE/"launcher.log"), "StandardErrorPath":str(STATE/"launcher.log"),
           "RunAtLoad":True, "KeepAlive":False, "ProcessType":"Background"}
    plist = STATE / "org.radiotalk.local.plist"
    existed = plist.exists()
    plist.write_bytes(plistlib.dumps(job))
    if existed:
        subprocess.run(["launchctl","bootout",f"gui/{os.getuid()}/org.radiotalk.local"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl","bootstrap",f"gui/{os.getuid()}",str(plist)],check=True)
    for attempt in range(60):
        try:
            data = info()
            if data.get("cluster_name") == "radiotalk-local":
                print(json.dumps(data, indent=2))
                return
        except OSError:
            pass
        time.sleep(1)
    raise SystemExit(f"Node did not become ready; inspect {STATE / 'launcher.log'}")


if __name__ == "__main__":
    main()
