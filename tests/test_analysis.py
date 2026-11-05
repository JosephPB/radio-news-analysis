import pytest
from radiotalk.analysis import RadioTalkSearch
from radiotalk.common import ROOT, load_json
from radiotalk.metrics import Metrics, matching_spans, time_bucket
from radiotalk.query import validate_query
from radiotalk.search import SearchBackend


@pytest.mark.parametrize('query', ['alpha NOT beta', '(Trump OR president) AND border NOT Canada',
                                  'alpha NOT (beta OR gamma)', 'alpha NOT beta NOT gamma'])
def test_explicit_not_shorthand(query):
    validate_query(query, load_json(ROOT/'config/query_policy.json'))


@pytest.mark.parametrize('query', ['alpha OR beta NOT gamma', 'alpha OR NOT beta', 'NOT alpha', 'alpha beta'])
def test_shorthand_does_not_open_ambiguous_or_unanchored_syntax(query):
    with pytest.raises(ValueError):
        validate_query(query, load_json(ROOT/'config/query_policy.json'))


@pytest.mark.parametrize('interval,expected', [('hour','2018-11-04T23:00:00Z'),
                                               ('day','2018-11-04T00:00:00Z'),
                                               ('week','2018-10-29T00:00:00Z')])
def test_utc_calendar_bucket_edges(interval, expected):
    assert time_bucket('2018-11-04T23:59:59.999999999Z', interval) == expected
    assert time_bucket('2018-11-05T00:00:00Z', interval) == '2018-11-05T00:00:00Z'


def test_positions_not_substrings_or_doc_frequency():
    tokens = [{'term': term, 'position': pos, 'start_offset': pos*2, 'end_offset': pos*2+1}
              for pos, term in enumerate(['a','a','a'])]
    spans = list(matching_spans(tokens, {'type': 'phrase', 'tokens': ['a','a']}))
    assert [(first['position'], last['position']) for first,last in spans] == [(0,1),(1,2)]
    tokens[1]['position'] = 8
    assert list(matching_spans(tokens, {'type':'phrase','tokens':['a','a']})) == []


def test_occurrence_metrics_have_exact_missing_buckets():
    metric = Metrics('hour','occurrences')
    metric.add({'segment_start_time':'2018-10-31T16:59:59Z','callsign':'TEST'},3)
    metric.add({'segment_start_time':'2018-10-31T17:00:00Z','callsign':'TEST'},2)
    result = metric.result()
    assert result['count'] == 5
    assert [bucket['count'] for bucket in result['timeline']] == [3,2]
    assert result['breakdowns']['show_name'] == [{'value':None,'count':5}]


def test_snapshot_replacement_is_rejected():
    class Client:
        def request(self,*args):
            return {'snips':{'settings':{'index':{'uuid':'replacement','blocks':{'write':'true'}}}}}
    api = RadioTalkSearch.__new__(RadioTalkSearch)
    api.backend = SearchBackend.__new__(SearchBackend)
    api.backend.client = Client()
    api.backend.indexes = {'snippets':'snips'}
    api.backend.index_uuids = {'snippets':'original'}
    with pytest.raises(RuntimeError,match='snapshot changed'):
        api._verify_snapshot()


@pytest.mark.parametrize('failure',['premature_end','changed_total','repeated_sort','excess_hits'])
def test_incomplete_pit_enumeration_always_closes_pit(failure):
    class Client:
        config = {'request':{'pit_keep_alive':'1m','page_size':1}}
        pages = 0
        closed = False
        def request(self,method,path,body=None,**kwargs):
            if 'point_in_time' in path:
                if method == 'DELETE': self.closed = True; return {}
                return {'pit_id':'test-pit'}
            self.pages += 1
            total = 2
            hits = [{'_id':str(self.pages),'sort':[self.pages]}]
            if failure == 'excess_hits': total = 0
            if self.pages == 2:
                if failure == 'premature_end': hits = []
                if failure == 'changed_total': total = 3
                if failure == 'repeated_sort': hits[0]['sort'] = [1]
            return {'hits':{'total':{'value':total,'relation':'eq'},'hits':hits}}
    backend = SearchBackend.__new__(SearchBackend)
    backend.client = Client(); backend.indexes = {'snippets':'test'}
    with pytest.raises(RuntimeError):
        with backend.pages('snippets',{}) as pages:
            list(pages)
    assert backend.client.closed


@pytest.mark.parametrize('start,end',[('',None),(123,None),(None,''),
                                    ('2018-10-31T17:00:00Z','2018-10-31T16:00:00Z')])
def test_invalid_bound_is_not_silently_an_unrestricted_query(start,end):
    api = RadioTalkSearch.__new__(RadioTalkSearch)
    with pytest.raises(ValueError):
        api.search('alpha',measurements=[{'id':'a','type':'term','text':'alpha'}],start=start,end=end)
