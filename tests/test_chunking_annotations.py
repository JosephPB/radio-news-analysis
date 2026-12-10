"""Retention explanations, exact rendering and timestamp validation on small inputs."""
from html.parser import HTMLParser

import pytest

from chunking.chunking import ChunkConfig, chunk_text
from chunking.pilot import highlighted_units
from chunking.utils import chunk_csv_row, chunk_provenance, normalize_context


def test_all_retention_roles_and_exact_offsets():
    text = 'Intro. Alpha. Bridge. Linked. Beta. Tail.'
    result = chunk_text(text, 'alpha AND beta', relevance_scorer=lambda values: [0,0,0,0.9,0.9,0])
    chunk, = result['chunks']
    assert chunk['text'] == text
    annotations = chunk['unit_annotations']
    assert [a['role'] for a in annotations] == ['surrounding_context','lexical','gap_bridge','semantic','both','surrounding_context']
    assert ''.join(text[a['start']:a['end']] for a in annotations) == text
    assert annotations[1]['positive_atoms'] == ['alpha']
    assert annotations[3]['similarity'] == 0.9
    assert chunk['start_boundary_reason'] == chunk['end_boundary_reason'] == 'source_edge'


@pytest.mark.parametrize('text,config,expected', [
    ('Alpha. One. Two. Three. Four. Beta.', ChunkConfig(context_units=0),
     [('source_edge','irrelevant_gap'),('irrelevant_gap','source_edge')]),
    ('Intro. Alpha. Tail.', ChunkConfig(context_units=0),
     [('context_padding_limit','context_padding_limit')]),
    ('Alpha. Jingle. Beta.', ChunkConfig(junk_phrases=('jingle',)),
     [('source_edge','junk_barrier'),('junk_barrier','source_edge')]),
])
def test_boundary_explanations(text, config, expected):
    result = chunk_text(text, 'alpha OR beta', config)
    assert [(c['start_boundary_reason'],c['end_boundary_reason']) for c in result['chunks']] == expected


def test_clipped_annotations_on_whitespace_and_custom_units():
    text = '  Alpha   Beta  '
    c, = chunk_text(text, 'alpha AND beta', units=[(0,7),(10,len(text))])['chunks']
    assert c['unit_annotations'][0]['start'] == 2
    assert c['unit_annotations'][-1]['end'] == 14
    assert all(c['start'] <= a['start'] < a['end'] <= c['end'] for a in c['unit_annotations'])


class PlainText(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]
    def handle_data(self,data): self.parts.append(data)


def test_highlighting_preserves_text_and_escapes_markup():
    text = 'Before <script>. Alpha & beta. After.'
    c, = chunk_text(text, 'alpha AND beta')['chunks']
    for full in (False,True):
        markup = highlighted_units(text,c,full_context=full)
        assert '<script>' not in markup and '&lt;script&gt;' in markup
        assert 'data-role="lexical"' in markup and 'data-role="surrounding_context"' in markup
        parser=PlainText();parser.feed(markup)
        assert ''.join(parser.parts) == (text if full else c['text'])


def source():
    return {'id':'context','content':'Alpha\nBeta','snippet_ids':['s1','s2'],
        'source_object_sha256':'hash', 'break_before':'span_cap', 'break_after':'gap',
        'incomplete_at_selection_edge':True,
        'members':[{'snippet_id':'s1','source_line':1,'start_offset':0,'end_offset':5,
                    'segment_start_time':'2018-10-31T12:00:00+02:00','segment_end_time':'2018-10-31T12:05:00+02:00'},
                   {'snippet_id':'s2','source_line':2,'start_offset':6,'end_offset':10,
                    'segment_start_time':'2018-10-31T10:30:00Z','segment_end_time':'2018-10-31T10:35:00Z'}]}


def test_timestamp_envelope_uses_instants_not_strings_and_csv_flags():
    r=normalize_context(source(),origin='fixture.csv')
    c, = chunk_text(r['text'],'alpha AND beta')['chunks']
    p=chunk_provenance(r,c)
    assert p['chunk_time_start']=='2018-10-31T12:00:00+02:00'
    assert p['chunk_time_end']=='2018-10-31T10:35:00Z'
    assert p['time_resolution']=='overlapping_snippet_envelope_not_word_timing'
    row=chunk_csv_row(r,c,p,'chunk','run')
    assert row['context_break_before']=='span_cap' and row['context_break_after']=='gap'
    assert row['incomplete_at_selection_edge'] is True
    assert row['start_boundary_reason']=='source_edge'
    assert 'lexical' in row['unit_annotations_json']


def test_timestamp_comparison_preserves_nanoseconds():
    raw=source()
    raw['members'][0].update(segment_start_time='2018-10-31T10:00:00.000000001Z',segment_end_time='2018-10-31T10:00:00.000000002Z')
    raw['members'][1].update(segment_start_time='2018-10-31T10:00:00Z',segment_end_time='2018-10-31T10:00:00.000000003Z')
    r=normalize_context(raw,origin='fixture.csv')
    c,=chunk_text(r['text'],'alpha AND beta')['chunks'];p=chunk_provenance(r,c)
    assert p['chunk_time_start']=='2018-10-31T10:00:00Z'
    assert p['chunk_time_end']=='2018-10-31T10:00:00.000000003Z'


@pytest.mark.parametrize('value',[None,123,'2018-10-31T12:00:00','2018-10-31T12:00:00+25:00','2018-02-30T12:00:00Z'])
def test_invalid_timestamp_rejected(value):
    raw=source();raw['members'][0]['segment_start_time']=value
    with pytest.raises(ValueError): normalize_context(raw,origin='fixture.csv')


def test_reversed_member_interval_rejected():
    raw=source();raw['members'][0]['segment_end_time']='2018-10-31T09:00:00Z'
    with pytest.raises(ValueError,match='precedes'): normalize_context(raw,origin='fixture.csv')


def test_real_fixture_passages_unchanged_from_pre_annotation_baseline():
    import hashlib
    import json
    from pathlib import Path
    from chunking.pilot import load_query
    from chunking.utils import read_contexts_csv
    root=Path(__file__).parent/'fixtures/chunking'
    expected=json.loads((root/'annotation_baseline.json').read_text())['contexts']
    actual={}
    for event in ('midterm_elections','hurricane_michael'):
        folder=root/event
        for record in read_contexts_csv(folder/'contexts.csv'):
            chunks=chunk_text(record['text'],load_query(folder/'query.yaml')['query'])['chunks']
            actual[record['id']]=[{**{k:c[k] for k in ('start','end','full_boolean_match','flattened_boolean_match')},
                                  'text_sha256':hashlib.sha256(c['text'].encode()).hexdigest()} for c in chunks]
    assert actual==expected
