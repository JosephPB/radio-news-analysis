"""Presentation tests use an explicit synthetic API receipt; no search substitute."""
import copy
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest
from radiotalk.common import ROOT,load_json
from radiotalk import ui_support as ui


class ReceiptAPI:
    def __init__(self):
        self.calls=[]
        self.backend=SimpleNamespace(corpus_id='fixture',build_hash='c'*64,
             coverage=['2018-10-31T16:00:00Z','2018-11-01T00:00:00Z'])

    def search(self,query,**kwargs):
        self.calls.append((query,copy.deepcopy(kwargs)))
        if query=='fail':raise ValueError('Unsupported synthetic query')
        result=load_json(ROOT/'tests/fixtures/ui/analysis.json')
        result['provenance']['request']={'query':query,**copy.deepcopy(kwargs)}
        return result


@pytest.fixture
def app(monkeypatch):
    api=ReceiptAPI()
    monkeypatch.setattr(ui,'connect_api',lambda path:api)
    monkeypatch.setattr(ui,'metadata_options',lambda api:{'callsign':['TEST'],'state':['CA'],'city':['Los Angeles'],'show_name':['News']})
    at=AppTest.from_file(str(ROOT/'radiotalk_processing/streamlit_app.py'),default_timeout=30).run()
    assert not at.exception
    at.text_area(key='query').input('alpha')
    at.text_area(key='terms').input('alpha')
    return at,api


def execute(at):
    next(button for button in at.button if button.label=='Execute search').click().run()
    assert not at.exception
    return at


def test_submission_scope_switch_and_chart_change_do_not_reexecute_api(app):
    at,api=app
    assert not at.metric and not api.calls
    execute(at)
    assert [(m.label,m.value) for m in at.metric[:3]]==[
        ('Matching snippets','1'),('Matching context windows','1'),('Snippets in matching contexts','2')]
    assert len(api.calls)==1
    at.radio(key='focus').set_value('Context windows').run()
    at.selectbox(key='plot_measure').set_value('Occurrences').run()
    assert not at.exception and len(api.calls)==1
    assert len(at.get('download_button'))==4
    assert any('alpha'==code.value for code in at.code)
    # Unsubmitted edits keep the prior executed request visible and immutable.
    at.text_area(key='query').input('not submitted').run()
    assert at.session_state.result['provenance']['request']['query']=='alpha'
    assert len(api.calls)==1


def test_filter_and_nanosecond_bound_delegation(app):
    at,api=app
    for key,value in [('callsigns','TEST'),('states','CA'),('cities','Los Angeles'),('shows','News')]:
        at.multiselect(key=key).select(value)
    at.text_input(key='exact_start').input('2018-10-31T16:00:00.000000001Z')
    at.selectbox(key='interval').set_value('week')
    execute(at)
    query,kwargs=api.calls[-1]
    assert query=='alpha'
    assert kwargs['filters']=={'callsigns':['TEST'],'states':['CA'],'cities':['Los Angeles'],'show_names':['News']}
    assert kwargs['start']=='2018-10-31T16:00:00.000000001Z' and kwargs['interval']=='week'
    assert kwargs['measurements']==[{'id':'term_1','type':'term','text':'alpha'}]


def test_failed_or_invalid_new_search_clears_old_metrics_and_downloads(app):
    at,api=app
    execute(at)
    at.text_area(key='query').input('fail')
    execute(at)
    assert at.error and not at.metric and not at.get('download_button')
    assert 'result' not in at.session_state
    at.text_area(key='query').input('alpha')
    execute(at)
    at.text_area(key='terms').input('')
    execute(at)
    assert 'explicit' in at.error[0].value and not at.metric


def test_conflicting_show_filter_fails_before_search(app):
    at,api=app
    at.multiselect(key='shows').select('News')
    at.checkbox(key='missing_show').check()
    execute(at)
    assert 'conflicts' in at.error[0].value and not api.calls


def test_chart_tooltips_use_literal_utc_labels_not_browser_local_time(app):
    import json
    at,api=app
    execute(at)
    chart=at.get('vega_lite_chart')[0]
    spec=json.loads(chart.proto.spec)
    assert spec['encoding']['x']['scale']['type']=='utc'
    tooltip=spec['encoding']['tooltip'][0]
    assert tooltip['field']=='bucket_utc' and tooltip['type']=='nominal'


def test_unavailable_endpoint_is_a_recoverable_ui_error(monkeypatch):
    def unavailable(path):raise ConnectionError('Local endpoint unavailable')
    monkeypatch.setattr(ui,'connect_api',unavailable)
    at=AppTest.from_file(str(ROOT/'radiotalk_processing/streamlit_app.py'),default_timeout=30).run()
    assert not at.exception
    assert 'Cannot connect' in at.error[0].value
    assert any(button.label=='Retry connection' for button in at.button)
    assert not at.metric and not at.get('download_button')
