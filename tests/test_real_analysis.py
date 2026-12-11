"""Read-only checks against the already indexed real development corpus."""
import os
import pytest
from radiotalk.analysis import RadioTalkSearch
from radiotalk_processing.scripts.verify_analysis import verify


@pytest.mark.integration
def test_representative_queries_on_real_corpus():
    config = os.environ.get('RADIOTALK_REAL_ANALYSIS_CONFIG')
    if not config:
        pytest.skip('Set RADIOTALK_REAL_ANALYSIS_CONFIG for real indexed sample validation')
    report = verify(RadioTalkSearch.from_config(config))
    assert report['indexed_counts'] == {'snippets':224669,'context':46406}
    assert len(report['checks']) == 6
    assert all(len(check['inspected_records']) == 4 for check in report['checks'])
