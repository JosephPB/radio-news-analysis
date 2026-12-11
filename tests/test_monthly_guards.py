"""Fast failure checks for orchestration, without downloading or indexing."""
from types import SimpleNamespace

import pytest

from radiotalk import monthly_corpus, october_verification
from radiotalk.common import ROOT, load_json, write_json


def test_release_inventory_and_configuration_are_independent():
    inventory = monthly_corpus.inventory()
    assert inventory['v1.0/monthly/2018_10.json.gz'][0] > 0
    original = load_json(ROOT/'config/opensearch/local.json')
    changed = monthly_corpus.month_config(original, '2018_11')
    assert changed['indexes']['context_alias'] == 'radiotalk_2018_11_context'
    assert original['indexes']['context_alias'] == 'radiotalk_context'


def test_ambiguous_or_missing_build_reports_are_rejected(tmp_path):
    with pytest.raises(ValueError, match='Expected one'): monthly_corpus.read_month_report(tmp_path)
    for name in ('one','two'):
        write_json(tmp_path/name/'build.json', {'status':'complete'})
    with pytest.raises(ValueError, match='found 2'): monthly_corpus.read_month_report(tmp_path)
    with pytest.raises(ValueError, match='exactly one'):
        october_verification.verify('unused', tmp_path/'unused.gz', tmp_path/'empty')


def test_monthly_runner_rejects_search_collection_profile(tmp_path):
    profile = tmp_path/'profile.json'
    write_json(profile, {'monthly_collection':{}})
    with pytest.raises(ValueError, match='original October'):
        monthly_corpus.run(SimpleNamespace(config=profile))


def test_incomplete_month_report_rejected_before_connection():
    with pytest.raises(ValueError, match='complete build'):
        monthly_corpus.check_month({}, '2018_11', {'source_inputs':[], 'status':'failed'}, 'checksum')
