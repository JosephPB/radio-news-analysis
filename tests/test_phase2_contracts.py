import json
from pathlib import Path
import pytest
from jsonschema import Draft202012Validator, FormatChecker

ROOT=Path(__file__).resolve().parents[1]

def load(path):
    return json.loads((ROOT/path).read_text())


def test_event_schema_and_example():
    assert {'date-time','uri'} <= FormatChecker().checkers.keys()
    schema = load('schemas/event_query.schema.json')
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(load('examples/events/development_election.json'))


@pytest.mark.parametrize('mutate',[
    lambda x:x.update(unknown_option=True),
    lambda x:x['time'].update(start_inclusive='2018-02-30T00:00:00Z'),
    lambda x:x.update(references=['not a URI']),
    lambda x:x['time'].update(start_inclusive='2018-10-31T16:00:00'),
    lambda x:x['measurements'][0].update(type='document_frequency'),
    lambda x:x['corpus'].update(manifest_sha256='unversioned'),
    lambda x:x['context_expansion'].update(seconds_before=301),
])
def test_event_schema_rejects_misleading_or_invalid_fields(mutate):
    example=load('examples/events/development_election.json');mutate(example)
    validator=Draft202012Validator(load('schemas/event_query.schema.json'), format_checker=FormatChecker())
    assert list(validator.iter_errors(example))


def test_mappings_preserve_analysis_provenance_and_time_precision():
    snippets=load('config/opensearch/radiotalk_snippets.json')
    context=load('config/opensearch/radiotalk_context.json')
    assert snippets['settings']['analysis']==context['settings']['analysis']
    for mapping in [snippets,context]:
        assert mapping['mappings']['dynamic']=='strict'
        fields=mapping['mappings']['properties']
        assert fields['content']['term_vector']=='with_positions_offsets'
        assert fields['content']['analyzer']==fields['content']['search_analyzer']=='radiotalk_text_v1'
        assert fields['segment_start_time']=={'type':'date_nanos','format':'strict_date_optional_time_nanos','ignore_malformed':False}
        assert all(fields[k]['type']=='keyword' for k in ['callsign','state','city','show_name'])
        assert 'source_object_sha256' in fields
    assert snippets['mappings']['properties']['original_record']['enabled'] is False
    assert context['mappings']['properties']['members']['enabled'] is False
    assert 'max_snippet_start_time' in context['mappings']['properties']


def test_profiles_have_identical_semantics_and_no_inline_credentials():
    local=load('config/opensearch/local.example.json');remote=load('config/opensearch/remote.example.json')
    for key in ['indexes','policies','request','snapshot','expected_engine_version','expected_lucene_version']:
        assert local[key]==remote[key]
    for profile in [local,remote]:
        assert profile['connection']['verify_certs'] is True
        assert 'password' not in profile['connection']
        assert profile['require_exact_engine_pin_before_indexing'] is True
        assert profile['request']['track_total_hits'] is True
        assert profile['request']['allow_partial_search_results'] is False


def test_search_request_keeps_time_filter_and_count_contract():
    request=load('examples/requests/context_search.json')
    assert request['track_total_hits'] is True
    assert request['query']['bool']['must'][0]['query_string']['default_field']=='content'
    filters=request['query']['bool']['filter']
    assert any('max_snippet_start_time' in x.get('range',{}) for x in filters)
    assert load('examples/requests/termvectors.json')['term_statistics'] is False
    assert request['aggs']['by_station']['composite']['sources'][0]['callsign']['terms']['missing_bucket'] is True


def test_saved_evidence_pins_the_current_policy_and_sample():
    import hashlib
    probe=load('docs/phase2_context_probe.json')
    manifest=load('docs/sample_manifest.json')
    assert probe['policy_file_sha256']==hashlib.sha256((ROOT/'config/context_policy.json').read_bytes()).hexdigest()
    assert probe['input_sample_sha256']==manifest['sample_sha256']
    assert probe['source_records']==manifest['records']
    assert probe['all_source_records_preserved_once'] is True
    event=load('examples/events/development_election.json')
    assert event['corpus']['manifest_sha256']==hashlib.sha256((ROOT/'docs/sample_manifest.json').read_bytes()).hexdigest()
