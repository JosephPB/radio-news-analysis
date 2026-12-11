"""Exercise the real Streamlit app against the already indexed development sample."""
import os
import pytest
from streamlit.testing.v1 import AppTest
from radiotalk.common import ROOT


@pytest.mark.integration
@pytest.mark.local_data
def test_research_interface_with_real_data(monkeypatch):
    config=os.environ.get('RADIOTALK_STREAMLIT_TEST_CONFIG')
    if not config:
        pytest.skip('Set RADIOTALK_STREAMLIT_TEST_CONFIG for real-data UI testing')
    monkeypatch.setenv('RADIOTALK_UI_CONFIG',config)
    at=AppTest.from_file(str(ROOT/'radiotalk_processing/streamlit_app.py'),default_timeout=60).run()
    assert not at.exception
    execute=lambda: next(b for b in at.button if b.label=='Execute search').click().run()
    execute()
    assert not at.exception and not at.error
    assert [m.value for m in at.metric[:3]]==['311','530','5,106']
    table=at.dataframe[0].value
    assert table.iloc[0]['matching_snippets']==318
    assert table.iloc[0]['matching_contexts']==831
    at.radio(key='focus').set_value('Context windows').run()
    at.selectbox(key='plot_measure').set_value('Occurrences').run()
    assert not at.exception
    assert at.session_state.result['documents']['context']['excerpts'][0]['neighboring_context']['snippets']
    # A quoted phrase goes through the same form and unchanged existing API.
    at.text_area(key='query').input('"Donald Trump"')
    at.text_area(key='terms').input('Trump')
    at.text_area(key='phrases').input('Donald Trump')
    execute()
    assert not at.exception and not at.error
    assert [m.value for m in at.metric[:2]]==['975','850']
    assert at.session_state.result['occurrence_counts']['matching_snippets']['phrase_1']==1024
    # Combined station/geography/show filtering uses exact available labels.
    at.text_area(key='query').input('Trump AND border')
    at.text_area(key='terms').input('Trump\nborder')
    at.text_area(key='phrases').input('')
    for key,value in [('callsigns','WHKT'),('states','VA'),('cities','Portsmouth'),('shows','Dennis Prager Show')]:
        at.multiselect(key=key).select(value)
    at.selectbox(key='interval').set_value('week')
    execute()
    assert not at.exception and not at.error
    result=at.session_state.result
    assert result['matching_snippet_count']>0
    assert result['provenance']['request']['filters']=={
        'callsigns':['WHKT'],'states':['VA'],'cities':['Portsmouth'],'show_names':['Dennis Prager Show']}
    assert all(hit['_source']['callsign']=='WHKT' for hit in result['documents']['snippets']['excerpts'])
    assert result['documents']['snippets']['timeline'][0]['key_as_string'].startswith('2018-10-29')
    # Exact narrow time bounds must preserve the snippet/context boundary rule.
    first=result['documents']['snippets']['excerpts'][0]['_source']
    at.text_input(key='exact_start').input(first['segment_start_time'])
    at.text_input(key='exact_end').input(first['segment_end_time'])
    execute()
    assert not at.exception and not at.error
    assert at.session_state.result['matching_snippet_count']==1
    assert at.session_state.result['matching_context_count']==0
    # Unsupported syntax must clear previous output rather than showing stale evidence.
    at.text_area(key='query').input('content:Trump')
    execute()
    assert not at.exception and at.error
    assert not at.metric and not at.get('download_button')
