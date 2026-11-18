import pytest
from radiotalk.common import ROOT,load_json
from radiotalk.query import validate_query
from radiotalk.search import SearchBackend, count_spans, successful, vector_tokens

POLICY=load_json(ROOT/'config/query_policy.json')


@pytest.mark.parametrize('query',[
 'alpha AND beta','alpha AND NOT (beta OR gamma)','(alpha OR gamma) AND beta',
 '"new york"','elect*','vo?e','alpha OR (beta AND NOT gamma)',r'foo\:bar','"foo:bar"',
])
def test_supported_raw_syntax(query):validate_query(query,POLICY)


@pytest.mark.parametrize('query',[
 '', 'alpha beta','alpha OR beta AND gamma','NOT alpha','alpha OR NOT beta',
 'content:alpha','_index:secret','foo.*:bar','alpha~2','"new york"~1','/regex/',
 'alpha AND NOT (beta OR NOT gamma)', '*alpha','a*','"new yor*"','alpha^2','+alpha','alpha AND','(alpha','alpha)',
])
def test_unsupported_syntax_fails_before_engine(query):
    with pytest.raises(ValueError):validate_query(query,POLICY)


def test_actual_occurrences_not_document_frequency():
    vector={'found':True,'term_vectors':{'content':{'terms':{'a':{'term_freq':3,'tokens':[
        {'position':0,'start_offset':0,'end_offset':1},
        {'position':1,'start_offset':2,'end_offset':3},
        {'position':2,'start_offset':4,'end_offset':5}]}}}}}
    tokens=vector_tokens(vector)
    assert count_spans(tokens,{'type':'term','tokens':['a']})==3
    assert count_spans(tokens,{'type':'phrase','tokens':['a','a']})==2


@pytest.mark.parametrize('response',[{'timed_out':True},{'_shards':{'failed':1}}, {'hits':{'total':{'value':10000,'relation':'gte'}}}])
def test_partial_results_cannot_be_called_exact(response):
    with pytest.raises(RuntimeError):successful(response)


@pytest.mark.parametrize('bound', ['', False, 0, '2018-10-31T16:00:00+00:60'])
@pytest.mark.parametrize('key', ['start', 'end'])
def test_lower_level_backend_rejects_invalid_bounds_before_network(key, bound):
    backend = SearchBackend.__new__(SearchBackend)
    backend.indexes = {'snippets':'unused'}
    with pytest.raises(ValueError):
        backend.query_body('Trump', 'snippets', **{key:bound})
