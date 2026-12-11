"""Keep moved command entry points usable without a repository working directory."""
import os
import subprocess
import sys

import pytest

from radiotalk.common import ROOT


SCRIPTS = sorted(
    '.'.join(path.relative_to(ROOT).with_suffix('').parts)
    for folder in ('radiotalk_processing/scripts', 'chuncking/scripts')
    for path in (ROOT / folder).glob('*.py')
    if path.name != '__init__.py'
)


@pytest.mark.parametrize('module', SCRIPTS)
def test_command_help_outside_checkout(module, tmp_path):
    # Mirror pytest's configured source roots in the child process, including
    # when running from an uninstalled checkout. Editable install is smoke-tested
    # separately without PYTHONPATH overrides.
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(
        str(ROOT / path) for path in ('.', 'radiotalk_processing/src', 'chuncking')
    ))
    result = subprocess.run(
        [sys.executable, '-m', module, '--help'], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert 'usage:' in result.stdout.lower()
    assert not list(tmp_path.iterdir())


def test_phase7_import_does_not_start_measurements():
    from radiotalk_processing.scripts import finish_phase7_measurements

    assert callable(finish_phase7_measurements.main)
