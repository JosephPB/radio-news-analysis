"""Generate private single-user Linux service files; never provision AWS or start jobs."""
import argparse
import getpass
import json
from pathlib import Path
import re


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--os-home', type=Path, required=True)
    parser.add_argument('--heap-gib', type=int, default=8)
    parser.add_argument('--output', type=Path, default=Path('.local/ec2'))
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    home = args.os_home.resolve()
    output = args.output.resolve()
    user = getpass.getuser()
    if args.heap_gib < 1 or args.heap_gib > 16:
        parser.error('Heap must be between 1 and 16 GiB for this recipe')
    for value in [str(repo), str(home), str(output), user]:
        if not re.fullmatch(r'[A-Za-z0-9_./-]+', value):
            parser.error('Use paths/usernames without spaces or shell/systemd special characters')
    if not (home/'bin/opensearch').is_file() or not (home/'jdk/bin/java').is_file():
        parser.error('First extract the verified OpenSearch 3.7.0 Linux tarball, including its JDK')
    if output.exists():
        parser.error('Output already exists; use a new directory and review differences')
    output.mkdir(parents=True)
    state = repo/'data/ec2'
    for name in ['index-data', 'logs', 'tmp']:
        (state/name).mkdir(parents=True, exist_ok=True)
    (output/'opensearch.yml').write_text(f'''cluster.name: radiotalk-private
node.name: radiotalk-ec2
network.host: 127.0.0.1
http.port: 9200
transport.port: 9300
discovery.type: single-node
path.data: {state}/index-data
path.logs: {state}/logs
action.auto_create_index: false
plugins.security.disabled: true
''')
    # Preserve the distribution's jvm.options and logging configuration: install
    # only this YAML into its existing config directory using the documented step.
    (output/'radiotalk-opensearch.service').write_text(f'''[Unit]
Description=RadioTalk private OpenSearch
After=network-online.target
[Service]
Type=simple
User={user}
WorkingDirectory={home}
Environment="OPENSEARCH_PATH_CONF={home}/config"
Environment="OPENSEARCH_JAVA_HOME={home}/jdk"
Environment="OPENSEARCH_TMPDIR={state}/tmp"
Environment="OPENSEARCH_JAVA_OPTS=-Xms{args.heap_gib}g -Xmx{args.heap_gib}g"
ExecStart={home}/bin/opensearch
Restart=on-failure
LimitNOFILE=65535
TimeoutStopSec=180
[Install]
WantedBy=multi-user.target
''')
    profile = json.loads((repo/'config/opensearch/oct2018.local.json').read_text())
    (output/'opensearch.json').write_text(json.dumps(profile, indent=2)+'\n')
    (output/'radiotalk-ui.service').write_text(f'''[Unit]
Description=RadioTalk private UI
After=network-online.target radiotalk-opensearch.service
[Service]
Type=simple
User={user}
WorkingDirectory={repo}
Environment="RADIOTALK_UI_CONFIG={output}/opensearch.json"
Environment="STREAMLIT_BROWSER_GATHER_USAGE_STATS=false"
ExecStart={repo}/.venv/bin/python -m streamlit run radiotalk_processing/streamlit_app.py --server.address=127.0.0.1 --server.port=8501
Restart=on-failure
[Install]
WantedBy=multi-user.target
''')
    print(f'Generated files in {output}; review and install using docs/aws.md. Nothing started.')


if __name__ == '__main__':
    main()
