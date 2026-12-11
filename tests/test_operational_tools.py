"""Platform-specific commands use mocked OS/process boundaries in all CI jobs."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from radiotalk_processing.scripts import local_opensearch, measure_process


def test_local_node_status_and_ownership_guard(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(local_opensearch, 'STATE', tmp_path)
    monkeypatch.setattr(local_opensearch, 'info', lambda: {'cluster_name': 'other'})
    monkeypatch.setattr(sys, 'argv', ['local', 'status'])
    local_opensearch.main()
    assert json.loads(capsys.readouterr().out)['cluster_name'] == 'other'
    for command in ('start', 'stop'):
        monkeypatch.setattr(sys, 'argv', ['local', command])
        with pytest.raises(SystemExit): local_opensearch.main()


def test_local_start_writes_isolated_launch_config(tmp_path, monkeypatch):
    state=tmp_path/'state'; home=tmp_path/'distribution'; (home/'config').mkdir(parents=True)
    for name in ('jvm.options','log4j2.properties'): (home/'config'/name).write_text('fixture')
    monkeypatch.setattr(local_opensearch, 'STATE', state)
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    answers=iter([None, {'cluster_name':'radiotalk-local'}])
    monkeypatch.setattr(local_opensearch, 'info', lambda: next(answers))
    calls=[]
    monkeypatch.setattr(local_opensearch.subprocess, 'run', lambda command, **kw: calls.append(command))
    monkeypatch.setattr(sys, 'argv', ['local', 'start', '--home', str(home), '--java-home', '/fixture/java'])
    local_opensearch.main()
    assert (state/'org.radiotalk.local.plist').is_file()
    assert 'network.host: 127.0.0.1' in (state/'config/opensearch.yml').read_text()
    assert calls[0][:2] == ['launchctl', 'bootstrap']


@pytest.mark.parametrize('monitor_fails', [False, True])
def test_process_measurement_keeps_exit_status_and_logs(tmp_path, monkeypatch, monitor_fails):
    class Child:
        pid=123
        returncode=7
        polls=0
        def poll(self):
            self.polls+=1
            return None if self.polls==1 else 7
        def wait(self, timeout): return 7
    monkeypatch.setattr(measure_process.subprocess, 'Popen', lambda *a, **k: Child())
    monkeypatch.setattr(measure_process.subprocess, 'check_output', lambda *a, **k: '10 1.5')
    monkeypatch.setattr(measure_process, 'hardware_info', lambda: {'fixture':True})
    monkeypatch.setattr(measure_process.platform, 'platform', lambda: 'CI-fixture')
    def fetch(path):
        if path=='/_nodes/process,jvm,os': return {'nodes': {'node': {'process': {'id':456}}}}
        if monitor_fails: raise RuntimeError('monitor unavailable')
        return {'nodes': {'node': {'jvm': {'mem': {'heap_used_in_bytes':10,'heap_max_in_bytes':20},'gc':{}}}}}
    monkeypatch.setattr(measure_process, 'fetch', fetch)
    monkeypatch.setattr(sys, 'argv', ['measure', '--output', str(tmp_path), '--', 'fixture-command'])
    with pytest.raises(SystemExit) as exc: measure_process.main()
    assert exc.value.code==7
    report=json.loads((tmp_path/'process.json').read_text())
    assert report['returncode']==7 and report['sample_count']==1
    assert report['monitor_errors']==int(monitor_fails)
    assert report['command']==['fixture-command']
    with pytest.raises(SystemExit) as exc: measure_process.main()
    assert exc.value.code==2
