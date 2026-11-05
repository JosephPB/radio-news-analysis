"""Bounded, test-only executable specification. Not an ingest/search backend.

Tokens are manually annotated in synthetic fixtures, not produced by a substitute
Lucene analyzer. No raw-query parser, HTTP client, index, or production API here.
"""
from collections import defaultdict
from decimal import Decimal
from fnmatch import fnmatchcase
from hashlib import sha256
import json


def ns(value):
    result = Decimal(str(value)) * 1_000_000_000
    if result != result.to_integral_value():
        raise ValueError("Sub-nanosecond input requires an explicit precision policy")
    return int(result)


def utf16_length(text):
    return len(text.encode('utf-16-le')) // 2


def parent(r):
    return r['audio_chunk_id'].rsplit('/', 1)[0]


def suffix(r):
    return int(r['audio_chunk_id'].rsplit('/', 1)[1])


def partition(r):
    return r.get('corpus_id', 'fixture'), r['source_object_sha256'], r['callsign'], parent(r)


def stable_id(payload):
    return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def windows(records, policy):
    """Bounded reference model; future ingestion must external-sort at large scale."""
    groups = defaultdict(list)
    for r in records:
        groups[partition(r)].append(r)
    output = []
    def emit(group, reason):
        if not group:
            return
        content = '\n'.join(r['content'] for r in group)
        offset = 0
        members = []
        for r in group:
            length = utf16_length(r['content'])
            members.append({'id':r['id'], 'start_offset':offset, 'end_offset':offset+length})
            offset += length + 1
        output.append({'id':stable_id({'policy':policy,'partition':partition(group[0]),'members':[r['id'] for r in group]}),
                       'records':list(group), 'content':content, 'members':members, 'break_after':reason})
    for key in sorted(groups):
        ordered = sorted(groups[key], key=lambda r:(ns(r['segment_start_time']), ns(r['segment_end_time']), suffix(r), r['source_line']))
        current = []
        for r in ordered:
            start, end = ns(r['segment_start_time']), ns(r['segment_end_time'])
            if end < start:
                raise ValueError('Invalid interval')
            blank = not r['content'].strip()
            oversize = end-start > policy['max_span_seconds']*10**9 or utf16_length(r['content']) > policy['max_content_utf16_units']
            reason = None
            if current:
                prev = current[-1]
                gap = start-ns(prev['segment_end_time'])
                if blank:
                    reason = 'empty_content'
                elif gap < 0:
                    reason = 'overlap'
                elif gap > policy['max_gap_seconds']*10**9:
                    reason = 'gap'
                elif suffix(r) != suffix(prev)+1:
                    reason = 'suffix_gap'
                elif any(r.get(k) != prev.get(k) for k in policy['break_on_metadata_change']):
                    reason = 'metadata'
                elif start//(86400*10**9) != ns(prev['segment_start_time'])//(86400*10**9):
                    reason = 'utc_day'
                elif end-ns(current[0]['segment_start_time']) > policy['max_span_seconds']*10**9:
                    reason = 'span_cap'
                elif len(current) >= policy['max_members']:
                    reason = 'member_cap'
                elif utf16_length('\n'.join(x['content'] for x in current+[r])) > policy['max_content_utf16_units']:
                    reason = 'text_cap'
            if reason:
                emit(current, reason)
                current = []
            current.append(r)
            if blank or oversize:
                emit(current, 'empty_content' if blank else 'oversize_singleton')
                current = []
        emit(current, 'partition_end')
    return output


def tokens(records):
    """Each token carries source ownership; only hand-annotated fixtures have tokens."""
    return [(token,r['id'],position) for r in records for position,token in enumerate(r['tokens'])]


def occurrences(records, target):
    stream = tokens(records)
    words = [t[0] for t in stream]
    kind, value = target['type'], target['text']
    if kind == 'phrase':
        phrase = value.split(' ')  # fixture values already canonical analyzed tokens
        starts = [i for i in range(len(words)-len(phrase)+1) if words[i:i+len(phrase)] == phrase]
        return [stream[i:i+len(phrase)] for i in starts]
    if kind == 'term':
        accept = lambda term: term == value
    elif kind == 'prefix':
        accept = lambda term: term.startswith(value)
    elif kind == 'wildcard':  # Boolean fixture leaf, not an event measurement type
        accept = lambda term: fnmatchcase(term, value)
    else:
        raise ValueError(kind)
    return [[t] for t in stream if accept(t[0])]


def matches(records, ast):
    if 'and' in ast:
        return all(matches(records, child) for child in ast['and'])
    if 'or' in ast:
        return any(matches(records, child) for child in ast['or'])
    if 'not' in ast:
        return not matches(records, ast['not'])
    return bool(occurrences(records, ast))


def eligible(records, start, end):
    return all(ns(start) <= ns(r['segment_start_time']) < ns(end) for r in records)
