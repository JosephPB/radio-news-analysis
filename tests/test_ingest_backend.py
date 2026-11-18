import copy
from decimal import Decimal
import gzip
import json
from pathlib import Path
import pytest
from radiotalk.client import Client, OpenSearchError, BulkWriter
from radiotalk.common import ROOT, epoch_ns, iso_ns, load_json, parse_time
from radiotalk.context import windows
from radiotalk.ingest import DiskSorter, inputs_for, normalize, raw_records
from phase2_reference import windows as reference_windows

POLICY=load_json(ROOT/'config/context_policy.json')
CASES=load_json(ROOT/'tests/fixtures/phase2/semantics.json')


def source():
    return {'source_release':'v1.0','source_object_sha256':'a'*64,'source_uri':'fixture','coverage':None}


def normalized(row):
    item=copy.deepcopy(row)
    # The synthetic case uses a station mismatch to prove station isolation;
    # production correctly treats this as an isolated invalid audio path.
    doc=normalize(item,item,{**source(),'source_object_sha256':row['source_object_sha256']},row['source_line'],'fixture','build')
    return doc


@pytest.mark.parametrize('case',CASES,ids=lambda c:c['name'])
def test_streaming_windows_match_phase2_specification(tmp_path,case):
    sorter=DiskSorter(tmp_path/'sort.sqlite')
    by_id={}
    try:
        for row in case['records']:
            doc=normalized(row)
            by_id[doc['id']]=row['id']
            sorter.add(doc)
        groups=list(windows(sorter.records(),POLICY))
        actual=sorted([by_id[r['id']] for r in records] for context,records in groups)
        assert actual==sorted(case['expected_windows'])
        assert sum(len(records) for context,records in groups)==len(case['records'])
    finally:
        sorter.close()


def test_timestamp_decimal_and_timezone():
    value=epoch_ns(Decimal('1541001600.000000001'))
    assert iso_ns(value)=='2018-10-31T16:00:00.000000001Z'
    assert parse_time('2018-10-31T18:00:00.000000001+02:00')==value
    with pytest.raises(ValueError):epoch_ns('1541001600.0000000001')


@pytest.mark.parametrize('offset', ['+00:60', '-01:99', '+24:00'])
def test_invalid_timezone_offsets_are_not_silently_normalized(offset):
    with pytest.raises(ValueError):parse_time('2018-10-31T16:00:00'+offset)


def test_gzip_stream_and_source_lines(tmp_path):
    p=tmp_path/'2018_10.json.gz'
    with gzip.open(p,'wt') as out:
        out.write(json.dumps(CASES[0]['records'][0])+'\n')
    item=inputs_for([p])[0]
    assert list(raw_records(item))[0][0]==1
    with pytest.raises(ValueError,match='Duplicate input'):inputs_for([p,p])


def test_required_fields_and_missing_optional():
    r=copy.deepcopy(CASES[0]['records'][0]);r.pop('show_name')
    doc=normalized(r)
    assert doc['show_name_missing'] and 'show_name' not in doc
    assert doc['original_record']==r
    r['content']=None
    with pytest.raises(ValueError,match='content'):normalized(r)


def test_tls_and_inline_credential_guards():
    conf=load_json(ROOT/'config/opensearch/local.json')
    conf['connection']['hosts']=['http://example.com:9200']
    with pytest.raises(ValueError,match='loopback'):Client(conf)
    conf['connection']['hosts']=['https://user:password@example.com']
    with pytest.raises(ValueError,match='inline credentials'):Client(conf)


def test_bulk_retries_only_failed_items(monkeypatch):
    conf=load_json(ROOT/'config/opensearch/local.json');client=Client(conf)
    attempts=[]
    def request(method,path,body,**kwargs):
        attempts.append(body)
        if len(attempts)==1:return {'items':[{'index':{'status':201}},{'index':{'status':429}}]}
        return {'items':[{'index':{'status':201}}]}
    monkeypatch.setattr(client,'request',request)
    monkeypatch.setattr('radiotalk.client.time.sleep',lambda x:None)
    client.bulk([('i','1',{'id':'1'}),('i','2',{'id':'2'})])
    assert len(attempts)==2
    assert len(attempts[1].splitlines())==2
    assert json.loads(attempts[1].splitlines()[0])['index']['_id']=='2'


def test_bulk_mapping_error_fails(monkeypatch):
    client=Client(load_json(ROOT/'config/opensearch/local.json'))
    monkeypatch.setattr(client,'request',lambda *a,**kw:{'items':[{'index':{'status':400,'error':'mapping'}}]})
    with pytest.raises(OpenSearchError):client.bulk([('i','1',{'id':'1'})])


def test_full_source_cannot_be_mixed_with_monthly_inputs(tmp_path):
    full=tmp_path/'radiotalk.json.gz';full.write_bytes(b'full')
    month=tmp_path/'2018_10.json.gz';month.write_bytes(b'month')
    with pytest.raises(ValueError,match='Full corpus cannot be mixed'):
        inputs_for([full,month])


def test_multiple_monthly_sources_are_accepted_without_loading_records(tmp_path):
    paths=[]
    for name in ['2018_10','2018_11']:
        path=tmp_path/(name+'.json.gz');path.write_bytes(name.encode());paths.append(path)
    assert [i['layout'] for i in inputs_for(paths)]==['monthly','monthly']


def test_parent_start_label_after_empty_parent():
    first=normalized(CASES[0]['records'][0]);first['content']=''
    second=normalized(CASES[0]['records'][1]);second['parent_audio_id']='another-parent'
    groups=list(windows([first,second],POLICY))
    assert len(groups)==2
    assert groups[1][0]['break_before']=='partition_start'
