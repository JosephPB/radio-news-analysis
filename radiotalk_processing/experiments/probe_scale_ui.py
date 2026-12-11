"""Measure real-backend Streamlit server execution and cached-view rerenders.

This is AppTest timing, not browser paint or network latency. Use a browser too.
"""
import argparse
import json
import os
from pathlib import Path
import time
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from radiotalk.analysis import RadioTalkSearch
from radiotalk.common import ROOT


def require_success(app, phase):
    errors = [str(item.value) for item in (*app.exception, *app.error)]
    if errors:
        raise RuntimeError(f'{phase}: ' + ' | '.join(errors))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    os.environ['RADIOTALK_UI_CONFIG']=str(Path(args.config).resolve())
    calls=[]
    original=RadioTalkSearch.search
    def measured(self,*a,**kw):
        calls.append({'query':a[0],'arguments':kw})
        return original(self,*a,**kw)
    report={}
    with patch.object(RadioTalkSearch,'search',measured):
        begin=time.perf_counter()
        app=AppTest.from_file(str(ROOT / 'radiotalk_processing/streamlit_app.py'),default_timeout=1800).run()
        require_success(app, "Initial connection")
        report['initial_connection_and_render_seconds']=time.perf_counter()-begin
        app.selectbox(key='interval').select('day')
        app.number_input(key='excerpt_limit').set_value(1)
        app.text_input(key='exact_start').set_value('2018-10-01T00:00:00Z')
        app.text_input(key='exact_end').set_value('2018-11-02T00:00:00Z')
        begin=time.perf_counter()
        next(button for button in app.button if button.label=='Execute search').click().run()
        require_success(app, "Search submission")
        report['submit_and_render_seconds']=time.perf_counter()-begin
        result=app.session_state['result']
        report['api_wall_seconds']=app.session_state['wall_seconds']
        report['query']=result['provenance']['request']
        report['counts']={k:result[k] for k in ['matching_snippet_count','matching_context_count','snippets_in_matching_contexts_count','occurrence_counts']}
        report['build_hash']=result['provenance']['build_hash']
        report['view_switch_seconds']=[]
        for view in ['Context windows','Snippets','Context windows']:
            begin=time.perf_counter();app.radio(key='focus').set_value(view).run()
            require_success(app, f"Switch to {view}")
            assert app.session_state['result']['provenance']['request_sha256']==result['provenance']['request_sha256']
            report['view_switch_seconds'].append(time.perf_counter()-begin)
        assert len(calls)==1
        report['analysis_calls_including_three_view_switches']=len(calls)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
