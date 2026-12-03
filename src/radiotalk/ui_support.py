"""Presentation, input and export adapters for the existing research API."""
import csv
from datetime import datetime, timezone
from html import escape
from html.parser import HTMLParser
import io
import json

from .analysis import RadioTalkSearch
from .common import parse_time

SCOPES = ('matching_snippets', 'matching_contexts', 'snippets_in_matching_contexts')
FIELDS = ('callsign', 'state', 'city', 'show_name')


def connect_api(path):
    return RadioTalkSearch.from_config(path)


def metadata_options(api):
    """Use the existing complete bucket retrieval; never search/filter locally."""
    # The backend already limits requests to the pinned physical indexes.
    dsl = {'match_all': {}}
    return {field: [bucket['key'][field] for bucket in api.backend.buckets('snippets', dsl, field)
                    if bucket['key'][field] is not None] for field in FIELDS}


def targets(terms, phrases, prefixes):
    result = []
    for kind, text in [('term', terms), ('phrase', phrases), ('prefix', prefixes)]:
        values = [line.strip() for line in text.splitlines() if line.strip()]
        if len(values) != len(set(values)):
            raise ValueError(f'Duplicate {kind} target')
        result.extend({'id': f'{kind}_{i+1}', 'type': kind, 'text': value} for i,value in enumerate(values))
    if not result:
        raise ValueError('Enter at least one explicit term, phrase, or prefix to count.')
    if len(result) > 32:
        raise ValueError('At most 32 count targets are supported.')
    return result


def bounds(start_date, start_time, end_date, end_time, exact_start='', exact_end=''):
    start = exact_start.strip() or datetime.combine(start_date, start_time, timezone.utc).isoformat().replace('+00:00','Z')
    end = exact_end.strip() or datetime.combine(end_date, end_time, timezone.utc).isoformat().replace('+00:00','Z')
    if parse_time(start) >= parse_time(end):
        raise ValueError('Start must precede the exclusive end.')
    return start, end


class _Highlight(HTMLParser):
    """Retain only engine emphasis; all source text and other tags are escaped."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.depth = [], 0

    def handle_starttag(self, tag, attrs):
        if tag == 'em' and not attrs:
            self.parts.append('<mark>'); self.depth += 1
        else:
            self.parts.append(escape(self.get_starttag_text()))

    def handle_endtag(self, tag):
        if tag == 'em' and self.depth:
            self.parts.append('</mark>'); self.depth -= 1
        else:
            self.parts.append(escape(f'</{tag}>'))

    def handle_data(self, text):
        self.parts.append(escape(text))

    def handle_comment(self, text):
        self.parts.append(escape('<!--'+text+'-->'))


def highlight_html(fragments):
    output = []
    for fragment in fragments:
        parser = _Highlight(); parser.feed(fragment); parser.close()
        output.append(''.join(parser.parts) + '</mark>'*parser.depth)
    return '<div class="transcript-highlight">' + '<br>…<br>'.join(output) + '</div>'


def occurrence_rows(result):
    return [{'id': value['id'], 'type': value['type'], 'target': value['text'],
             **{scope: result['occurrence_counts'].get(scope,{}).get(value['id']) for scope in SCOPES}}
            for value in result['measurements']]


def series(result, focus, measure, target_id=None, occurrence_scope=None):
    """Reshape API buckets only. No query interpretation or counting here."""
    if measure == 'Occurrences':
        scope = occurrence_scope or ('matching_snippets' if focus == 'snippets' else 'matching_contexts')
        metric = result['occurrence_aggregations'][scope][target_id]
        return metric['timeline'], metric['breakdowns'], f'Occurrences · {scope} · {target_id}'
    doc = result['documents'][focus]
    timeline = [{'start': bucket['key_as_string'], 'count': bucket['doc_count']} for bucket in doc['timeline']]
    breakdowns = {field: [{'value': bucket['key'][field], 'count': bucket['doc_count']} for bucket in values]
                  for field, values in doc['breakdowns'].items()}
    return timeline, breakdowns, f'Matching {"snippets" if focus == "snippets" else "context windows"}'


def json_export(result):
    return (json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode('utf-8')


def _csv(rows, columns):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        safe = {key: ("'"+value if isinstance(value,str) and value.startswith(('=','+','-','@','\t','\r')) else value)
                for key,value in row.items()}
        writer.writerow(safe)
    return stream.getvalue().encode('utf-8-sig')


def aggregate_csv(result):
    request = result['provenance']['request']
    base = {'query': request['query'], 'filters_json': json.dumps(request['filters'],ensure_ascii=False),
            'start': request['start'], 'end': request['end'], 'interval':request['interval'], 'timezone':'UTC',
            'request_sha256': result['provenance']['request_sha256'], 'build_hash': result['provenance']['build_hash']}
    rows = []
    definitions = {target['id']:target for target in result['measurements']}
    def add(unit, scope, count, kind='total', dimension='', value='', target_id=''):
        rows.append({**base,'unit':unit,'scope':scope,'target_id':target_id,'kind':kind,
                     'target_type':definitions.get(target_id,{}).get('type',''),
                     'target_text':definitions.get(target_id,{}).get('text',''),
                     'dimension':dimension,'value':value,'count':count})
    for scope,key in [('matching_snippets','matching_snippet_count'),('matching_contexts','matching_context_count'),
                      ('snippets_in_matching_contexts','snippets_in_matching_contexts_count')]:
        add('snippets' if scope != 'matching_contexts' else 'context_windows', scope, result[key])
    for focus,scope in [('snippets','matching_snippets'),('context','matching_contexts')]:
        timeline, breakdowns, _ = series(result,focus,'Document matches')
        unit = 'snippets' if focus == 'snippets' else 'context_windows'
        for bucket in timeline: add(unit,scope,bucket['count'],'timeline','UTC',bucket['start'])
        for field,buckets in breakdowns.items():
            for bucket in buckets: add(unit,scope,bucket['count'],'breakdown',field,json.dumps(bucket['value'],ensure_ascii=False))
    for scope,metrics in result['occurrence_aggregations'].items():
        for target,metric in metrics.items():
            add('occurrences',scope,metric['count'],target_id=target)
            for bucket in metric['timeline']: add('occurrences',scope,bucket['count'],'timeline','UTC',bucket['start'],target)
            for field,buckets in metric['breakdowns'].items():
                for bucket in buckets: add('occurrences',scope,bucket['count'],'breakdown',field,json.dumps(bucket['value'],ensure_ascii=False),target)
    metric = result['constituent_aggregations']
    for bucket in metric['timeline']: add('snippets','snippets_in_matching_contexts',bucket['count'],'timeline','UTC',bucket['start'])
    for field,buckets in metric['breakdowns'].items():
        for bucket in buckets: add('snippets','snippets_in_matching_contexts',bucket['count'],'breakdown',field,json.dumps(bucket['value'],ensure_ascii=False))
    columns = [*base, 'unit','scope','target_id','target_type','target_text','kind','dimension','value','count']
    return _csv(rows,columns)


def excerpts_csv(result, focus):
    """Exactly the returned excerpts. Never label these rows as every matching hit."""
    rows = []
    for hit in result['documents'][focus]['excerpts']:
        source = hit['_source']
        rows.append({'scope':focus,'id':hit['_id'],'start':source['segment_start_time'],
                     'end':source['segment_end_time'], **{field:source.get(field) for field in FIELDS},
                     'content':source['content'],'source_object_sha256':source['source_object_sha256'],
                     'source_line':source.get('source_line'), 'parent_audio_id':source['parent_audio_id'],
                     'snippet_ids_json':json.dumps(source.get('snippet_ids',[source['id']])),
                     'request_sha256':result['provenance']['request_sha256']})
    columns = ['scope','id','start','end',*FIELDS,'content','source_object_sha256','source_line','parent_audio_id','snippet_ids_json','request_sha256']
    return _csv(rows,columns)
