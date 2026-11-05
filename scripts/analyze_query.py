"""Complete RadioTalk search/analysis command; no UI or ingestion."""
import argparse
import json
from pathlib import Path
from jsonschema import ValidationError

from radiotalk.analysis import RadioTalkSearch
from radiotalk.common import write_json
from radiotalk.events import read_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('config/opensearch/local.json'))
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--query')
    selection.add_argument('--event', type=Path)
    parser.add_argument('--settings', type=Path, help='Required to bind a portable saved event')
    parser.add_argument('--start'); parser.add_argument('--end')
    for name in ('term', 'phrase', 'prefix', 'callsign', 'state', 'city', 'show'):
        parser.add_argument('--' + name, action='append', default=[])
    parser.add_argument('--missing-show', action='store_true', default=None)
    parser.add_argument('--interval', choices=['hour', 'day', 'week'], default=None)
    parser.add_argument('--limit', type=int, default=3)
    parser.add_argument('--before', type=int, default=None)
    parser.add_argument('--after', type=int, default=None)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    definitions = [{'id': f'{kind}_{i}', 'type': kind, 'text': value}
                   for kind in ('term', 'phrase', 'prefix') for i, value in enumerate(getattr(args, kind))]
    filters = {key: getattr(args, name) for name, key in [('callsign', 'callsigns'), ('state', 'states'),
               ('city', 'cities'), ('show', 'show_names')] if getattr(args, name)}
    if args.missing_show is not None:
        filters['show_name_missing'] = args.missing_show
    if args.event and (definitions or filters or any(value is not None for value in
                     (args.start, args.end, args.interval, args.before, args.after))):
        parser.error('Saved event selections/measurements cannot be overridden')
    if not args.event and (not definitions or args.settings):
        parser.error('Raw queries require explicit --term/--phrase/--prefix targets; --settings is for saved events')
    try:
        api = RadioTalkSearch.from_config(args.config)
        if args.event:
            result = api.search_event(read_json(args.event), settings=read_json(args.settings) if args.settings else None,
                                      excerpt_limit=args.limit)
        else:
            result = api.search(args.query, measurements=definitions, start=args.start, end=args.end,
                                filters=filters, interval=args.interval or 'hour', excerpt_limit=args.limit,
                                seconds_before=60 if args.before is None else args.before,
                                seconds_after=60 if args.after is None else args.after)
        if args.output:
            write_json(args.output, result)
            print(json.dumps({key: result[key] for key in ('status', 'matching_snippet_count', 'matching_context_count',
                                                          'snippets_in_matching_contexts_count', 'occurrence_counts')}, indent=2))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError, ValidationError) as exc:
        parser.exit(2, f'Analysis failed: {exc}\n')


if __name__ == '__main__':
    main()
