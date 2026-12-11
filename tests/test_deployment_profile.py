import copy
import json

import pytest
from radiotalk.common import ROOT, load_json
from radiotalk.profiles import configured_profile
from radiotalk_processing.scripts.configure_profile import main

LOCAL=load_json(ROOT/'config/opensearch/local.json')
REMOTE=load_json(ROOT/'config/opensearch/remote.example.json')


def test_existing_profiles_remain_unchanged_without_overrides():
    for template in (LOCAL,REMOTE):
        before=copy.deepcopy(template)
        assert configured_profile(template,{})==template
        assert template==before


def test_external_aliases_and_capacity_only_do_not_change_search_contract():
    env={'RADIOTALK_SNIPPETS_ALIAS':'study_snippets','RADIOTALK_CONTEXT_ALIAS':'study_context',
         'RADIOTALK_SHARDS':'2','RADIOTALK_REPLICAS':'0',
         'RADIOTALK_OPENSEARCH_PASSWORD':'DO_NOT_PERSIST_THIS_VALUE'}
    profile=configured_profile(REMOTE,env)
    assert profile['indexes']['snippets_alias']=='study_snippets'
    assert profile['indexes']['context_alias']=='study_context'
    assert profile['index_settings']=={'number_of_shards':2,'number_of_replicas':0}
    for key in ('policies','request','snapshot','expected_engine_version','expected_lucene_version','connection'):
        assert profile[key]==REMOTE[key]
    assert env['RADIOTALK_OPENSEARCH_PASSWORD'] not in json.dumps(profile)


@pytest.mark.parametrize('env',[
 {'RADIOTALK_SNIPPETS_ALIAS':'Bad.Name'}, {'RADIOTALK_CONTEXT_ALIAS':'_reserved'},
 {'RADIOTALK_SNIPPETS_ALIAS':''}, {'RADIOTALK_SHARDS':'0'}, {'RADIOTALK_REPLICAS':'-1'},
 {'RADIOTALK_SHARDS':'1.5'}, {'RADIOTALK_SNIPPETS_ALIAS':'same','RADIOTALK_CONTEXT_ALIAS':'same'}])
def test_invalid_deployment_values_fail(env):
    with pytest.raises(ValueError):configured_profile(LOCAL,env)


def test_reject_inline_secrets_in_custom_template():
    template=copy.deepcopy(REMOTE);template['connection']['password']='example-not-real'
    with pytest.raises(ValueError,match='inline secret'):configured_profile(template,{})


def test_cli_uses_environment_and_protects_existing_profile(tmp_path,monkeypatch):
    output=tmp_path/'deployment'/'profile.json'
    monkeypatch.setenv('RADIOTALK_PROFILE_TEMPLATE',str(ROOT/'config/opensearch/local.json'))
    monkeypatch.setenv('RADIOTALK_CONFIG',str(output))
    monkeypatch.setenv('RADIOTALK_CONTEXT_ALIAS','external_context')
    main([])
    profile=json.loads(output.read_text())
    assert profile['indexes']['context_alias']=='external_context'
    before=output.read_bytes()
    with pytest.raises(SystemExit) as exc:main([])
    assert exc.value.code==2 and output.read_bytes()==before


def test_inline_url_and_unknown_credential_headers_are_not_copied():
    for change in ({'hosts':['https://user:secret@example.invalid:9200']},
                   {'headers':{'Authorization':'not-a-real-token'}}):
        template=copy.deepcopy(REMOTE);template['connection'].update(change)
        with pytest.raises(ValueError):configured_profile(template,{})


def test_existing_client_resolves_runtime_url_and_credentials(monkeypatch):
    from radiotalk.client import Client
    monkeypatch.setenv('RADIOTALK_OPENSEARCH_URLS','https://research.example.invalid:9200')
    monkeypatch.setenv('RADIOTALK_OPENSEARCH_USERNAME','test-user')
    monkeypatch.setenv('RADIOTALK_OPENSEARCH_PASSWORD','test-only-value')
    monkeypatch.delenv('RADIOTALK_OPENSEARCH_CA_CERT',raising=False)
    profile=configured_profile(REMOTE,{'RADIOTALK_SNIPPETS_ALIAS':'research_snippets'})
    client=Client(profile)  # creates no network request
    assert client.hosts==['https://research.example.invalid:9200']
    assert client.headers['Authorization'].startswith('Basic ')
    assert 'test-only-value' not in json.dumps(profile)
