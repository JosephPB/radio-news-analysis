"""Complete synchronous research API over one pinned immutable index pair."""
from copy import deepcopy
from datetime import datetime, timezone
import time
import subprocess

from jsonschema import Draft202012Validator, FormatChecker

from .client import Client
from .common import ROOT, identity, load_json, parse_time
from .events import bind_event
from .search import SearchBackend


class RadioTalkSearch:
    """Endpoint-only API. Explicit measurements avoid guessing what a Boolean occurrence means."""
    def __init__(self, client):
        self.backend = SearchBackend(client)

    @classmethod
    def from_config(cls, path):
        return cls(Client.from_path(path))

    def _verify_snapshot(self):
        backend = self.backend
        for scope, names in backend.indexes.items():
            for index in names.split(','):
                expected = backend.index_uuids.get(index) if hasattr(backend, 'corpus_ids') else backend.index_uuids[scope]
                settings = backend.client.request('GET', f'/{index}/_settings')[index]['settings']['index']
                if settings['uuid'] != expected or str(settings.get('blocks', {}).get('write')).lower() != 'true':
                    raise RuntimeError('Indexed snapshot changed during analysis; result is incomplete')

    @staticmethod
    def _in_selection(source, start, end, filters):
        timestamp = parse_time(source['segment_start_time'])
        if start and timestamp < parse_time(start) or end and timestamp >= parse_time(end):
            return False
        fields = {'callsigns': 'callsign', 'states': 'state', 'cities': 'city', 'show_names': 'show_name'}
        if any(source.get(field) not in filters[key] for key, field in fields.items() if key in filters):
            return False
        if 'show_name_missing' in filters and source['show_name_missing'] != filters['show_name_missing']:
            return False
        return not filters.get('speaker_scope_ids') or source.get('speaker_scope_id') in filters['speaker_scope_ids']

    def _decorate(self, hit, scope, before, after, start, end, filters):
        backend = self.backend
        sources = backend.source_snippets(hit['_id'], hit.get('_index')) if scope == 'context' else [hit['_source']]
        if scope == 'context':
            hit['source_snippets'] = sources
        left = backend.expand(sources[0]['id'], before, 0)
        right = backend.expand(sources[-1]['id'], 0, after)
        represented = {source['id'] for source in sources}
        by_id = {source['id']: source for source in left['snippets'] + sources + right['snippets']}
        rows = []
        for source in sorted(by_id.values(), key=lambda s: (parse_time(s['segment_start_time']), s['id'])):
            rows.append({**source, 'expanded_only': source['id'] not in represented,
                         'outside_requested_selection': not self._in_selection(source, start, end, filters),
                         'different_context_window': source['context_id'] != sources[0]['context_id']})
        hit['neighboring_context'] = {
            'unit': 'display_only', 'affects_counts': False, 'same_parent_only': True,
            'requested_start': left['requested_start'], 'requested_end': right['requested_end'],
            'selection': 'snippet_starts_in_requested_interval_plus_matched_constituents',
            'available_start': rows[0]['segment_start_time'],
            'available_end': max(r['segment_end_time'] for r in rows),
            'coverage_note': 'Only released snippets in this capture parent are available; gaps are not filled.',
            'snippets': rows}

    def search(self, query, *, measurements, start=None, end=None, filters=None,
               interval='hour', excerpt_limit=3, seconds_before=60, seconds_after=60):
        """Return exact S/C/U counts, scoped occurrences/aggregations, excerpts and neighbors.

        Exhaustive counting streams bounded PIT/term-vector pages. Excerpt limits
        apply only to display, never to counts. Errors raise; no partial success.
        UTC hour/day/week buckets use snippet starts (first source token for occurrences).
        """
        if type(excerpt_limit) is not int or not 0 <= excerpt_limit <= 100:
            raise ValueError('excerpt_limit must be an integer from 0 to 100')
        for value in (seconds_before, seconds_after):
            if type(value) is not int or not 0 <= value <= 300:
                raise ValueError('Context expansion must be an integer from 0 to 300 seconds')
        if interval not in ('hour', 'day', 'week'):
            raise ValueError('Invalid interval')
        if not isinstance(query, str) or filters is not None and not isinstance(filters, dict):
            raise ValueError('Expected a query string and metadata filter object')
        for bound in (start, end):
            if bound is not None:
                if not isinstance(bound, str):
                    raise ValueError('Time bounds must be ISO timestamp strings')
                parse_time(bound)
        if start is not None and end is not None and parse_time(start) >= parse_time(end):
            raise ValueError('Start must precede end')
        backend = self.backend
        definitions = deepcopy(measurements)
        filters = deepcopy(filters or {})
        request = dict(query=query, measurements=definitions, start=start, end=end, filters=filters,
                       interval=interval, excerpt_limit=excerpt_limit, seconds_before=seconds_before, seconds_after=seconds_after)
        # Validate measurements before any expensive result enumeration.
        backend.measurements(definitions)
        started = datetime.now(timezone.utc).isoformat()
        clock = time.monotonic()
        self._verify_snapshot()
        documents, occurrence_counts, occurrence_aggregations = {}, {}, {}
        counted = {}
        for scope in ('snippets', 'context'):
            documents[scope] = backend.search(query, scope, start=start, end=end, filters=filters,
                                              limit=excerpt_limit, interval=interval, breakdowns=True)
            counted[scope] = backend.occurrences(query, scope, definitions, start=start, end=end,
                                                filters=filters, aggregations=True, interval=interval)
            expected = documents[scope]['matching_document_count']
            if counted[scope]['processed_matching_documents'] != expected:
                raise RuntimeError('Document totals differ from exhaustive enumeration')
            if sum(bucket['doc_count'] for bucket in documents[scope]['timeline']) != expected:
                raise RuntimeError('Document timeline does not reconcile')
            for buckets in documents[scope]['breakdowns'].values():
                if sum(bucket['doc_count'] for bucket in buckets) != expected:
                    raise RuntimeError('Document breakdown does not reconcile')
            occurrence_counts.update(counted[scope]['occurrence_counts'])
            occurrence_aggregations.update(counted[scope]['occurrence_aggregations'])
            for hit in documents[scope]['excerpts']:
                self._decorate(hit, scope, seconds_before, seconds_after, start, end, filters)
        underlying = documents['context']['snippets_in_matching_contexts_count']
        if underlying != counted['context']['snippets_in_matching_contexts_count']:
            raise RuntimeError('Constituent snippet totals do not reconcile')
        self._verify_snapshot()
        try:
            revision = subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True,stderr=subprocess.DEVNULL).strip()
            dirty = bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True,stderr=subprocess.DEVNULL).strip())
        except (OSError, subprocess.CalledProcessError):
            revision, dirty = None, None
        provenance = {
            'analysis_contract': 'radiotalk-analysis-v1', 'input_dialect': 'radiotalk-boolean-v1-with-not-shorthand',
            'request': request, 'request_sha256': identity(request), 'build_hash': backend.build_hash,
            'corpus_id': backend.corpus_id, 'physical_indexes': deepcopy(backend.indexes), 'index_uuids': deepcopy(backend.index_uuids),
            'engine_version': backend.version['number'], 'lucene_version': backend.version['lucene_version'],
            'execution_code_hash': backend.execution_code_hash, 'execution_git_commit': revision, 'execution_git_dirty': dirty,
            'limits': deepcopy(backend.policy['limits']), 'request_settings': deepcopy(backend.client.config['request']),
            'indexed_metadata': deepcopy(backend.meta), 'source_selection_coverage': deepcopy(backend.coverage),
            'started_at_utc': started, 'finished_at_utc': datetime.now(timezone.utc).isoformat(),
            'elapsed_seconds': round(time.monotonic() - clock, 3),
            'processed_matching_documents': {scope: value['processed_matching_documents'] for scope, value in counted.items()},
            'completed_pages': {scope: value['completed_pages'] for scope,value in counted.items()},
            'query_dsl': {scope: deepcopy(documents[scope]['query_dsl']) for scope in documents}}
        return {
            'status': 'complete', 'matching_snippet_count': documents['snippets']['matching_document_count'],
            'matching_context_count': documents['context']['matching_document_count'],
            'snippets_in_matching_contexts_count': underlying,
            'excluded_partial_contexts_count': documents['context']['excluded_partial_contexts_count'],
            'measurements': counted['snippets']['measurements'], 'occurrence_counts': occurrence_counts,
            'occurrence_aggregations': occurrence_aggregations,
            'constituent_aggregations': counted['context']['constituent_aggregations'],
            'documents': documents, 'provenance': provenance,
            'notes': ['Occurrence totals belong to explicit targets and named populations, never to the whole Boolean expression.',
                      'Highlights are escaped presentation hints; positional measurements determine occurrence counts.',
                      'Context boundaries can suppress cross-snippet matches; display expansion never changes counts.',
                      'Source captures may overlap or repeat speech; these are raw released-record counts.',
                      'Occurrence timelines use the first source token owner’s snippet start, not word-level audio time.']}

    def search_event(self, event, *, settings=None, excerpt_limit=3):
        """Execute a saved portable event, verified binding receipt, or execution definition."""
        event = deepcopy(event)
        receipt = None
        if 'event_name' in event:
            if settings is None:
                raise ValueError('Portable events require explicit execution settings')
            receipt = bind_event(event, settings)
            definition = receipt['execution_definition']
        elif 'binding_schema_version' in event:
            if settings is not None:
                raise ValueError('Cannot override a binding receipt')
            keys = ('corpus', 'semantics_version', 'context_policy_id', 'timeline', 'context_expansion')
            receipt = bind_event(event['saved_event'], {key: event['execution_definition'][key] for key in keys})
            if receipt != event:
                raise ValueError('Binding receipt or definition hashes were altered')
            definition = receipt['execution_definition']
        else:
            if settings is not None:
                raise ValueError('Cannot override an execution definition')
            definition = event
        Draft202012Validator(load_json(ROOT/'schemas/event_query.schema.json'), format_checker=FormatChecker()).validate(definition)
        backend = self.backend
        if definition['corpus'] != {'id': backend.corpus_id, 'manifest_sha256': backend.meta['snippets']['input_manifest_sha256']}:
            raise ValueError('Event corpus does not match the pinned indexed snapshot')
        result = self.search(definition['query'], measurements=definition['measurements'],
                             start=definition['time']['start_inclusive'], end=definition['time']['end_exclusive'],
                             filters=definition['filters'], interval=definition['timeline']['interval'],
                             excerpt_limit=excerpt_limit, seconds_before=definition['context_expansion']['seconds_before'],
                             seconds_after=definition['context_expansion']['seconds_after'])
        requested = definition['occurrence_scopes']
        for key in ('occurrence_counts', 'occurrence_aggregations'):
            result[key] = {scope: value for scope, value in result[key].items() if scope in requested}
        result['provenance']['event_definition'] = definition
        result['provenance']['event_definition_sha256'] = identity(definition)
        if receipt is not None:
            result['provenance']['saved_event_binding'] = receipt
        return result
