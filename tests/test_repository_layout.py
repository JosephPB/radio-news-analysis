"""Keep moved command entry points usable without a repository working directory."""
import os
import subprocess
import sys

import pytest

from radiotalk.common import ROOT


SCRIPTS = sorted(
    '.'.join(path.relative_to(ROOT).with_suffix('').parts)
    for folder in ('radiotalk_processing/scripts', 'chuncking/scripts',
                   'radiotalk_processing/experiments', 'chuncking/experiments')
    for path in (ROOT / folder).glob('*.py')
    if path.name != '__init__.py'
)


@pytest.mark.parametrize('module', SCRIPTS)
def test_command_help_outside_checkout(module, tmp_path):
    # Exercise the installed package, not pytest's injected source paths.
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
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


def test_libraries_do_not_depend_on_command_packages():
    import ast

    for folder in ('radiotalk_processing/src/radiotalk', 'chuncking/src/chunking'):
        for path in (ROOT / folder).rglob('*.py'):
            for node in ast.walk(ast.parse(path.read_text())):
                modules = ([node.module or ''] if isinstance(node, ast.ImportFrom)
                           else [alias.name for alias in node.names] if isinstance(node, ast.Import)
                           else [])
                assert not any(module.startswith(('radiotalk_processing', 'chuncking'))
                               for module in modules), f'{path}:{node.lineno}'


@pytest.mark.parametrize('old,new,name', [
    ('radiotalk_processing.scripts.download', 'radiotalk.download', 'download'),
    ('radiotalk_processing.scripts.create_sample', 'radiotalk.sample', 'create_sample'),
    ('radiotalk_processing.scripts.analyze', 'radiotalk.quality', 'distribution'),
    ('radiotalk_processing.scripts.run_context_queries', 'radiotalk.query_definitions', 'definition'),
    ('radiotalk_processing.scripts.run_context_queries', 'radiotalk.context_export', 'export'),
    ('radiotalk_processing.scripts.run_monthly_corpus', 'radiotalk.monthly_corpus', 'run'),
    ('chuncking.scripts.run_chunking_queries', 'chunking.radio_queries', 'run_query'),
    ('chuncking.scripts.run_chunking_sample_pilot', 'chunking.sample_pilot', 'run'),
    ('radiotalk_processing.scripts.finish_phase7_measurements',
     'radiotalk_processing.experiments.finish_phase7_measurements', 'main'),
])
def test_previous_imports_delegate_to_canonical_implementation(old, new, name):
    from importlib import import_module

    assert getattr(import_module(old), name) is getattr(import_module(new), name)
