"""Streamlit presentation of the existing RadioTalkSearch API."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time

import altair as alt
import pandas as pd
import streamlit as st

from radiotalk.common import ROOT
from radiotalk import ui_support as ui

st.set_page_config(page_title='RadioTalk · Research', page_icon='📻', layout='wide')
st.markdown('''<style>
.block-container {padding-top:1.6rem; padding-bottom:2rem; max-width:1500px}
h1 {font-size:2rem!important; letter-spacing:-.04em}
h2 {font-size:1.25rem!important}
textarea {font-family:ui-monospace,SFMono-Regular,Menlo,monospace!important}
.transcript-highlight {line-height:1.65; font-size:1rem; color:inherit; padding:.3rem 0}
.transcript-highlight mark {background:#d4eee8; color:#123b32; padding:0 .12rem; border-radius:2px}
[data-testid="stMetricValue"] {font-size:1.8rem}
[data-testid="stMetricLabel"] {min-height:2.8rem}
[data-testid="stMetricLabel"] p {white-space:normal; overflow:visible; text-overflow:clip; font-size:.82rem}
</style>''',unsafe_allow_html=True)


def connect():
    config = str(Path(os.environ.get('RADIOTALK_UI_CONFIG', ROOT/'config/opensearch/local.json')).resolve())
    if st.session_state.get('config_path') != config:
        for key in ('api','options','result','wall_seconds'):
            st.session_state.pop(key,None)
    if 'api' not in st.session_state:
        api = ui.connect_api(config)
        options = ui.metadata_options(api)
        st.session_state.update(api=api, options=options, config_path=config)
    return st.session_state.api


try:
    api = connect()
except Exception as exc:
    st.title('RadioTalk Research')
    st.error(f'Cannot connect to the configured search API: {exc}')
    st.code('RADIOTALK_UI_CONFIG=config/opensearch/local.json .venv/bin/python -m streamlit run radiotalk_processing/streamlit_app.py')
    if st.button('Retry connection'):
        st.rerun()
    st.stop()

with st.sidebar:
    st.markdown('### RadioTalk')
    st.caption('RESEARCH WORKSPACE')
    focus_label = st.radio('Result unit', ['Snippets','Context windows'], key='focus')
    focus = 'snippets' if focus_label == 'Snippets' else 'context'
    st.caption('Both populations are counted. This selection controls plots, summaries and excerpts.')
    st.divider()
    st.text(f'Corpus: {api.backend.corpus_id}')
    st.caption(f'Pinned build {api.backend.build_hash[:16]}')
    if api.backend.coverage:
        st.caption('Indexed source selection (UTC)')
        st.code('\n'.join(api.backend.coverage),language=None)
    if st.button('Reconnect to current indexes'):
        for key in ('api','options','result','wall_seconds'):
            st.session_state.pop(key,None)
        st.rerun()

st.caption('MIT RADIOTALK / TRANSCRIPT RESEARCH')
st.title('Search the radio record')

coverage = api.backend.coverage or ['2018-10-01T00:00:00Z','2019-04-01T00:00:00Z']
start_default,end_default = [datetime.fromisoformat(value.replace('Z','+00:00')) for value in coverage]
with st.form('research_query'):
    query = st.text_area('Raw Boolean query', 'Trump AND border',height=112,key='query')
    st.caption('AND · OR · NOT · (parentheses) · "quoted phrases" · bounded prefix* / wildcards')
    count_columns = st.columns(3)
    terms = count_columns[0].text_area('Terms to count · one per line','Trump\nborder',height=84,key='terms')
    phrases = count_columns[1].text_area('Phrases to count · one per line','',height=84,key='phrases')
    prefixes = count_columns[2].text_area('Prefixes to count · literal prefix only','',height=84,key='prefixes')
    with st.expander('Date range and metadata filters',expanded=False):
        dates = st.columns(4)
        start_date = dates[0].date_input('Start date · UTC',start_default.date(),key='start_date')
        start_time = dates[1].time_input('Start time · inclusive',start_default.time().replace(tzinfo=None),key='start_time')
        end_date = dates[2].date_input('End date · UTC',end_default.date(),key='end_date')
        end_time = dates[3].time_input('End time · exclusive',end_default.time().replace(tzinfo=None),key='end_time')
        cols = st.columns(4)
        callsigns = cols[0].multiselect('Callsign',st.session_state.options['callsign'],key='callsigns')
        states = cols[1].multiselect('State',st.session_state.options['state'],key='states')
        cities = cols[2].multiselect('City',st.session_state.options['city'],key='cities')
        shows = cols[3].multiselect('Show',st.session_state.options['show_name'],key='shows')
        missing_show = st.checkbox('Only records with missing show metadata',key='missing_show')
        exact = st.columns(2)
        exact_start = exact[0].text_input('Exact start override · optional ISO timestamp',key='exact_start')
        exact_end = exact[1].text_input('Exact end override · optional ISO timestamp',key='exact_end')
    controls = st.columns(4)
    interval = controls[0].selectbox('Timeline interval',['hour','day','week'],key='interval')
    excerpt_limit = controls[1].number_input('Excerpts per population',min_value=0,max_value=100,value=5,step=1,key='excerpt_limit')
    before = controls[2].number_input('Context before · seconds',min_value=0,max_value=300,value=60,step=10,key='before')
    after = controls[3].number_input('Context after · seconds',min_value=0,max_value=300,value=60,step=10,key='after')
    execute = st.form_submit_button('Execute search',type='primary',width='stretch')

if execute:
    # Clear previous evidence before validation/execution: failed requests must
    # never leave stale metrics or downloads looking like the new query's answer.
    st.session_state.pop('result',None)
    st.session_state.pop('wall_seconds',None)
    try:
        measurements = ui.targets(terms,phrases,prefixes)
        start,end = ui.bounds(start_date,start_time,end_date,end_time,exact_start,exact_end)
        filters = {key:value for key,value in [('callsigns',callsigns),('states',states),('cities',cities),('show_names',shows)] if value}
        if missing_show:
            filters['show_name_missing'] = True
        if missing_show and shows:
            raise ValueError('Missing-show selection conflicts with selected show names.')
        clock = time.monotonic()
        with st.spinner('Executing complete analysis over the pinned corpus…'):
            result = api.search(query,measurements=measurements,start=start,end=end,filters=filters,
                                interval=interval,excerpt_limit=excerpt_limit,seconds_before=before,seconds_after=after)
        st.session_state.result = result
        st.session_state.wall_seconds = time.monotonic()-clock
    except Exception as exc:
        st.error(f'Search failed: {exc}')

if 'result' not in st.session_state:
    st.info('Submit a Boolean expression and explicit count targets to run an analysis.')
    st.stop()

result = st.session_state.result
request = result['provenance']['request']
st.divider()
st.caption('EXECUTED QUERY')
st.code(request['query'],language=None)
metrics = st.columns(4)
metrics[0].metric('Matching snippets',f"{result['matching_snippet_count']:,}")
metrics[1].metric('Matching context windows',f"{result['matching_context_count']:,}")
metrics[2].metric('Snippets in matching contexts',f"{result['snippets_in_matching_contexts_count']:,}")
metrics[3].metric('Execution time',f"{st.session_state.wall_seconds:.2f} s")
if result['excluded_partial_contexts_count']:
    st.caption(f"{result['excluded_partial_contexts_count']:,} metadata-eligible context windows excluded at time boundaries.")
if any(doc.get('requested_bounds_within_source_selection') is False for doc in result['documents'].values()):
    st.warning('Requested dates extend beyond the indexed source selection. Counts cover available records only.')

analysis_tab, excerpts_tab, executed_tab = st.tabs(['Analysis','Excerpts & context','Executed request & export'])
with analysis_tab:
    st.subheader('Occurrence counts')
    st.caption('Raw analyzed occurrences in each selected population. Counts belong to explicit targets; a Boolean expression has no single occurrence total.')
    st.dataframe(ui.occurrence_rows(result),hide_index=True,width='stretch',column_config={
        'matching_snippets':'In matching snippets','matching_contexts':'In matching context text',
        'snippets_in_matching_contexts':'Within constituent snippets'})
    selectors = st.columns([1,2,2])
    measure = selectors[0].selectbox('Plot & summary unit',['Document matches','Occurrences'],key='plot_measure')
    ids = [value['id'] for value in result['measurements']]
    # Rerunning with fewer/different targets must not retain an invalid selection.
    if st.session_state.get('plot_target') not in ids:
        st.session_state.plot_target = ids[0]
    labels = {value['id']:f"{value['type']}: {value['text']}" for value in result['measurements']}
    target_id = selectors[1].selectbox('Measurement',ids,format_func=lambda value:labels[value],key='plot_target',disabled=measure!='Occurrences')
    scope_labels = {'matching_snippets':'Matching snippets','matching_contexts':'Matching context text',
                    'snippets_in_matching_contexts':'Within constituent snippets'}
    scope = selectors[2].selectbox('Occurrence population',ui.SCOPES,index=0 if focus=='snippets' else 1,
                                 format_func=lambda value:scope_labels[value],key=f'occurrence_scope_{focus}',disabled=measure!='Occurrences')
    timeline,breakdowns,unit_label = ui.series(result,focus,measure,target_id,scope)
    st.subheader(f'Timeline · {unit_label}')
    if timeline:
        frame = pd.DataFrame(timeline)
        frame['start'] = pd.to_datetime(frame['start'],utc=True,format='ISO8601')
        frame['bucket_utc'] = frame['start'].dt.strftime('%Y-%m-%d %H:%M UTC')
        chart = alt.Chart(frame).mark_bar(color='#146b77').encode(
            x=alt.X('start:T',title=f"UTC · {request['interval']}",scale=alt.Scale(type='utc')),
            y=alt.Y('count:Q',title=unit_label,axis=alt.Axis(format='d')),
            tooltip=[alt.Tooltip('bucket_utc:N',title='Bucket'),alt.Tooltip('count:Q',format=',')]
        ).properties(height=235)
        st.altair_chart(chart,width='stretch')
    else:
        st.info('No matching records in this population.')
    st.subheader('Metadata summaries')
    tabs = st.tabs(['Station / callsign','State','City','Show'])
    for tab,field in zip(tabs,ui.FIELDS):
        with tab:
            rows = [{'value': bucket['value'] if bucket['value'] is not None else '(missing)', 'missing':bucket['value'] is None, 'count':bucket['count']} for bucket in breakdowns[field]]
            rows.sort(key=lambda row:row['count'],reverse=True)
            st.caption(f'{unit_label} · {len(rows):,} categories · complete bucket totals')
            st.dataframe(rows,hide_index=True,width='stretch')

with excerpts_tab:
    doc = result['documents'][focus]
    hits = doc['excerpts']
    st.subheader(f"{'Snippet' if focus=='snippets' else 'Context window'} excerpts")
    st.caption(f"Showing {len(hits):,} of {doc['matching_document_count']:,} matches. Highlight fragments are presentation aids. All counts include every match.")
    for i,hit in enumerate(hits,1):
        source = hit['_source']
        with st.container(border=True):
            st.caption(f"{i} · {source['callsign']} · {source['segment_start_time']} · {source.get('city','?')}, {source.get('state','?')} · {source.get('show_name','(missing show)')}")
            fragments = hit.get('highlight',{}).get('content',[])
            if fragments:
                st.markdown(ui.highlight_html(fragments),unsafe_allow_html=True)
            else:
                st.text(source['content'])
            neighbors = hit['neighboring_context']
            with st.expander(f"Surrounding transcript · {len(neighbors['snippets'])} snippets",expanded=False):
                st.caption(f"Display only · requested {neighbors['requested_start']} → {neighbors['requested_end']} · same capture parent")
                for row in neighbors['snippets']:
                    flags = [label for key,label in [('expanded_only','expanded only'),('outside_requested_selection','outside filters/time'),('different_context_window','other context window')] if row.get(key)]
                    st.caption(' · '.join([row['segment_start_time'],row.get('speaker_id','?'),row.get('show_name','(missing show)'),*flags]))
                    st.text(row['content'] or '[empty transcript]')
            with st.expander('Full transcript & provenance',expanded=False):
                st.code(source['content'],language=None,wrap_lines=True)
                st.json({key:source[key] for key in ('id','audio_chunk_id','parent_audio_id','source_object_sha256','source_line','snippet_ids','quality_flags','break_before','break_after') if key in source},expanded=False)
    if not hits:
        st.info('No excerpts returned. The executed excerpt limit and exact totals are available in the request tab.')

with executed_tab:
    st.subheader('Exact executed request')
    st.code(json.dumps(request,ensure_ascii=False,indent=2),language='json')
    st.caption(f"Request {result['provenance']['request_sha256']} · build {result['provenance']['build_hash']}")
    buttons = st.columns(4)
    suffix = result['provenance']['request_sha256'][:12]
    buttons[0].download_button('Analysis JSON',ui.json_export(result),f'radiotalk-{suffix}.json','application/json',on_click='ignore',width='stretch')
    buttons[1].download_button('Aggregates CSV',ui.aggregate_csv(result),f'radiotalk-{suffix}-aggregates.csv','text/csv',on_click='ignore',width='stretch')
    buttons[2].download_button('Returned excerpts CSV',ui.excerpts_csv(result,focus),f'radiotalk-{suffix}-{focus}-excerpts.csv','text/csv',on_click='ignore',width='stretch')
    buttons[3].download_button('Request JSON',ui.json_export(request),f'radiotalk-{suffix}-request.json','application/json',on_click='ignore',width='stretch')
    st.caption('JSON contains the complete analysis and bounded excerpts. Aggregate CSV includes all count/timeline/metadata buckets and units. Excerpt CSV includes only the returned rows for the selected result unit.')
    with st.expander('Executed OpenSearch DSL & snapshot provenance'):
        st.json(result['provenance'],expanded=False)
