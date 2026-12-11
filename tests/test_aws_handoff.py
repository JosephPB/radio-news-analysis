"""Offline checks: no AWS provisioning, source download or backend requests."""
import json
import sys
from pathlib import Path
import pytest
from radiotalk_processing.scripts import prepare_ec2
from radiotalk_processing.experiments import run_month_experiment
from radiotalk import monitoring as measure_process


def test_generate_private_services_and_refuse_overwrite(tmp_path, monkeypatch):
    home = tmp_path/'opensearch-3.7.0'
    for name in ['bin/opensearch', 'jdk/bin/java']:
        target = home/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    # Redirect the inferred checkout to an isolated fixture.
    repo = tmp_path/'repo'
    source = Path(__file__).resolve().parents[1]/'config/opensearch/oct2018.local.json'
    target = repo/'config/opensearch/oct2018.local.json'
    target.parent.mkdir(parents=True)
    target.write_text(source.read_text())
    monkeypatch.setattr(prepare_ec2, '__file__', str(repo/'radiotalk_processing/scripts/prepare_ec2.py'))
    output = tmp_path/'generated'
    monkeypatch.setattr(sys, 'argv', ['prepare_ec2', '--os-home', str(home), '--output', str(output)])
    prepare_ec2.main()
    assert 'network.host: 127.0.0.1' in (output/'opensearch.yml').read_text()
    service = (output/'radiotalk-opensearch.service').read_text()
    assert '-Xms8g -Xmx8g' in service and f'{home}/config' in service
    assert '--server.address=127.0.0.1' in (output/'radiotalk-ui.service').read_text()
    assert json.loads((output/'opensearch.json').read_text())['index_settings']['number_of_replicas'] == 0
    with pytest.raises(SystemExit):
        prepare_ec2.main()


def test_month_runner_rejects_other_month_before_backend(tmp_path, monkeypatch):
    source = tmp_path/'2018_11.json.gz'
    source.write_bytes(b'not October')
    monkeypatch.setattr(sys, 'argv', ['runner', '--config', 'unused', '--input', str(source), '--stage', 'ingest'])
    with pytest.raises(SystemExit):
        run_month_experiment.main()
    assert not (tmp_path/'builds').exists()


def test_month_runner_rejects_wrong_october_checksum(tmp_path, monkeypatch):
    source = tmp_path/'2018_10.json.gz'
    source.write_bytes(b'incomplete October')
    monkeypatch.setattr(sys, 'argv', ['runner', '--config', 'unused', '--input', str(source), '--stage', 'ingest'])
    with pytest.raises(SystemExit):
        run_month_experiment.main()


def test_linux_hardware_does_not_call_mac_sysctl(monkeypatch):
    monkeypatch.setattr(measure_process.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(measure_process.subprocess, 'check_output', lambda *a, **k: pytest.fail('must not invoke sysctl'))
    assert 'logical_cpus' in measure_process.hardware_info()
