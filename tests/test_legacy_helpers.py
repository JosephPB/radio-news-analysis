"""Archived helpers stay testable without spaCy/MiniLM downloads or Excel I/O."""
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

from radiotalk.common import ROOT


@pytest.fixture
def legacy(monkeypatch):
    monkeypatch.setitem(sys.modules, 'spacy', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'sentence_transformers',
                        SimpleNamespace(SentenceTransformer=None, util=None))
    spec = importlib.util.spec_from_file_location('legacy_fixture', ROOT/'chuncking/src/chunking/legacy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_legacy_mission_configuration_and_file_discovery(legacy, tmp_path):
    mission = tmp_path/'mission'; mission.mkdir()
    config = {'keywords':['peace'], 'country_words':['Congo'], 'topic_words':['peace'],
              'junk_phrases':[], 'text_col':'Translation', 'sim_threshold':0.45}
    (mission/'config.json').write_text(json.dumps(config))
    assert legacy.discover_missions(tmp_path) == ['mission']
    assert legacy.load_config(mission) == config
    raw, processed = map(Path, legacy.get_paths(mission))
    (raw/'a.xlsx').touch(); (raw/'b.xlsx').touch(); (raw/'ignored.csv').touch()
    (processed/'b_proc.xlsx').touch()
    pending, skipped = legacy.discover_files(str(raw), str(processed))
    assert Path(pending[0][0]).name == 'a.xlsx'
    assert Path(skipped[0][0]).name == 'b.xlsx'
    assert legacy._config_suffix('config_union.json') == '_union'
    (mission/'config.json').write_text('{}')
    with pytest.raises(KeyError): legacy.load_config(mission)


def test_legacy_keyword_filter_and_sentence_boundaries(legacy):
    rows = pd.DataFrame({'Translation':['Peace in Congo', 'Peace in France', 'Sport in Congo']})
    assert legacy.stage1_keyword_filter(rows, ['peace'], ['Congo'])['Translation'].tolist() == ['Peace in Congo']
    assert legacy.is_question('What happened?')
    assert legacy.starts_thank_you('Thank you for joining.')
    assert legacy.should_delete('This is a station jingle', ['station jingle'])
    assert legacy.extract_relevant_sentences('', [], None, 0.45) == ([], [], [])
