"""Generate an annotated review of only the six committed RadioTalk contexts."""
import argparse
import html
import json
from pathlib import Path
import re

from chunking.pilot import run_pilot, review_card, ROLE_LABELS
from chunking.utils import chunk_provenance
from radiotalk.common import ROOT


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args()
    root=args.output_dir
    if root.exists(): raise FileExistsError(root)
    root.mkdir(parents=True)
    sections=[]; summaries={}; css=None
    for event in ('midterm_elections','hurricane_michael'):
        fixture=ROOT/'tests/fixtures/chunking'/event
        folder=root/event
        manifest=run_pilot(fixture/'contexts.csv',fixture/'query.yaml',folder,both_levels=True)
        summaries[event]=manifest['counts']
        page=(folder/'review.html').read_text()
        if css is None: css=re.search(r'<style>(.*?)</style>',page,re.S).group(1)
        cards=[]
        with (folder/'contexts.jsonl').open() as stream:
            for line in stream:
                item=json.loads(line);record=item['record']
                for chunk in item['extraction']['chunks']:
                    cards.append(review_card(record,chunk,chunk_provenance(record,chunk)))
        sections.append(f'<section><h2>{html.escape(event.replace("_"," ").title())}</h2>'
            f'<pre>{html.escape(manifest["definition"]["query"])}</pre>'
            f'<p><a href="{event}/chunks_flattened_boolean.csv">Flattened CSV</a> · '
            f'<a href="{event}/chunks_full_boolean.csv">Full Boolean CSV</a></p>'+''.join(cards)+'</section>')
    legend=''.join(f'<span class="{role}">{label}</span>' for role,label in ROLE_LABELS.items())
    page=('<!doctype html><html lang="en"><meta charset="utf-8"><title>Annotated radio sample</title>'
        f'<style>{css}</style><h1>Why each passage was retained</h1>'
        '<p>Six real RadioTalk contexts · seven flattened passages · six full Boolean matches.</p>'
        '<p>Same segmentation and passages; no length limits. This offline fixture review uses lexical relevance. '
        'Semantic colours are available when semantic scoring is enabled; no embedding model was run here.</p>'
        f'<div class="legend" aria-label="Retention reason colour key">{legend}</div>'
        '<p>Green marks units with query terms. Amber marks context bridging relevant units. '
        'Grey marks surrounding context. Hover for evidence and offsets; expand the original context or unit annotations below each passage. '
        'Colour records the extraction rule, not human-verified topic relevance.</p>'
        +''.join(sections)+'</html>')
    (root/'review.html').write_text(page,encoding='utf-8')
    (root/'summary.json').write_text(json.dumps(summaries,indent=2)+'\n')
    print(root/'review.html')


if __name__=='__main__': main()
