import copy
import csv
from datetime import date,time
import io
import json

import pytest
from radiotalk.common import ROOT,load_json
from radiotalk import ui_support as ui

FIXTURE = load_json(ROOT/'tests/fixtures/ui/analysis.json')


def test_targets_are_explicit_and_not_derived_from_boolean_expression():
    assert ui.targets(' alpha\n beta\n','new york','elect') == [
        {'id':'term_1','type':'term','text':'alpha'}, {'id':'term_2','type':'term','text':'beta'},
        {'id':'phrase_1','type':'phrase','text':'new york'}, {'id':'prefix_1','type':'prefix','text':'elect'}]
    for args in [('', '', ''), ('alpha\nalpha','',''), ('\n'.join(map(str,range(33))),'','')]:
        with pytest.raises(ValueError): ui.targets(*args)


def test_utc_half_open_bounds_and_exact_nanoseconds():
    args = (date(2018,10,31),time(16),date(2018,11,1),time(0))
    assert ui.bounds(*args)==('2018-10-31T16:00:00Z','2018-11-01T00:00:00Z')
    assert ui.bounds(*args,exact_start='2018-10-31T16:00:00.000000001Z')[0].endswith('000000001Z')
    with pytest.raises(ValueError): ui.bounds(*args,exact_end='2018-10-31T16:00:00Z')


def test_highlight_retains_only_unattributed_engine_emphasis():
    rendered = ui.highlight_html(['&lt;script&gt;literal&lt;/script&gt; <em>alpha</em>',
                                  '<img src=x onerror=alert(1)><em onclick=x>beta</em>'])
    assert '<mark>alpha</mark>' in rendered
    assert '<script>' not in rendered and '<img ' not in rendered
    assert 'onclick=x>' not in rendered
    assert '&lt;script&gt;literal&lt;/script&gt;' in rendered
    assert '&lt;img' in rendered


def test_complete_aggregate_export_has_scopes_units_targets_and_provenance():
    rows=list(csv.DictReader(io.StringIO(ui.aggregate_csv(FIXTURE).decode('utf-8-sig'))))
    occurrence_totals=[row for row in rows if row['unit']=='occurrences' and row['kind']=='total']
    assert len(occurrence_totals)==3
    assert {row['scope'] for row in occurrence_totals}==set(ui.SCOPES)
    assert all(row['count']=='3' and row['target_text']=='alpha' and row['target_type']=='term' for row in occurrence_totals)
    doc_totals=[row for row in rows if row['unit']!='occurrences' and row['kind']=='total']
    assert [(r['scope'],r['count']) for r in doc_totals]==[('matching_snippets','1'),('matching_contexts','1'),('snippets_in_matching_contexts','2')]
    assert all(row['query']=='alpha' and row['request_sha256']=='b'*64 and row['timezone']=='UTC' for row in rows)


def test_excerpt_exports_preserve_text_but_do_not_claim_full_hit_coverage():
    result=copy.deepcopy(FIXTURE)
    content='alpha, "quoted"\nUnicode café'
    result['documents']['snippets']['excerpts'][0]['_source']['content']=content
    result['documents']['snippets']['matching_document_count']=100
    rows=list(csv.DictReader(io.StringIO(ui.excerpts_csv(result,'snippets').decode('utf-8-sig'))))
    assert len(rows)==1 and rows[0]['content']==content and rows[0]['scope']=='snippets'
    assert json.loads(ui.json_export(result))==result


def test_csv_neutralizes_spreadsheet_formulas_and_json_keeps_original():
    result=copy.deepcopy(FIXTURE);result['provenance']['request']['query']='=formula'
    rows=list(csv.DictReader(io.StringIO(ui.aggregate_csv(result).decode('utf-8-sig'))))
    assert rows[0]['query']=="'=formula"
    assert json.loads(ui.json_export(result))['provenance']['request']['query']=='=formula'


def test_display_uses_api_series_without_recounting_text():
    timeline,breakdowns,label=ui.series(FIXTURE,'context','Occurrences','term_1','snippets_in_matching_contexts')
    assert timeline==FIXTURE['occurrence_aggregations']['snippets_in_matching_contexts']['term_1']['timeline']
    assert breakdowns['callsign']==[{'value':'TEST','count':3}]
    assert ui.occurrence_rows(FIXTURE)[0]['matching_snippets']==3
