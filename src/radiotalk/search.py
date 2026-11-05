"""Pinned-snapshot searches and exact positional occurrence counts; no web framework."""
from collections import Counter
from contextlib import contextmanager
import re
from radiotalk.common import ROOT, identity, load_json, parse_time, iso_ns, utf16_length, file_hash
from radiotalk.query import validate_query, guard_expansions


def successful(response):
    if response.get("timed_out") or response.get("_shards",{}).get("failed",0):
        raise RuntimeError("Incomplete search: timeout or failed shard")
    total=response.get("hits",{}).get("total")
    if total is not None and total.get("relation")!="eq":
        raise RuntimeError("Search returned an inexact hit count")
    return response


def vector_tokens(document):
    if document.get("error") or not document.get("found",False):
        raise RuntimeError("Missing/failed term vector")
    tokens=[]
    for term,entry in document.get("term_vectors",{}).get("content",{}).get("terms",{}).items():
        raw=entry.get("tokens",[])
        if entry["term_freq"]!=len(raw):raise RuntimeError("Truncated term-vector token positions")
        tokens.extend({"term":term,**item} for item in raw)
    tokens.sort(key=lambda t:t["position"])
    if len({t["position"] for t in tokens})!=len(tokens):raise RuntimeError("Token graphs are not supported")
    return tokens


def count_spans(tokens,target):
    if target["type"]=="prefix":return sum(t["term"].startswith(target["tokens"][0]) for t in tokens)
    terms=target["tokens"]
    positions={t["position"]:t["term"] for t in tokens}
    return sum(all(positions.get(p+i)==term for i,term in enumerate(terms)) for p,value in positions.items() if value==terms[0])


class SearchBackend:
    def __init__(self,client):
        self.client=client
        self.version=client.version()["version"]
        self.policy=load_json(ROOT/client.config["policies"]["query"])
        aliases=[client.config["indexes"][k] for k in ("snippets_alias","context_alias")]
        resolved=client.request("GET",f"/_alias/{','.join(aliases)}")
        self.indexes={}
        hashes=set()
        self.meta={}
        for scope,alias in zip(("snippets","context"),aliases):
            names=[name for name,data in resolved.items() if alias in data["aliases"]]
            if len(names)!=1:raise ValueError("Each alias must resolve to one immutable index")
            name=names[0]
            mapping=client.request("GET",f"/{name}/_mapping")[name]["mappings"]
            meta=mapping["_meta"]
            hashes.add(meta["build_hash"])
            if meta.get("query_policy_sha256")!=identity(self.policy):raise ValueError("Query policy differs from the indexed build")
            local_context=load_json(ROOT/client.config["policies"]["context"])
            if meta.get("context_policy_sha256")!=identity(local_context):raise ValueError("Context policy differs from the indexed build")
            mapping_path=ROOT/'config/opensearch'/('radiotalk_snippets.json' if scope=='snippets' else 'radiotalk_context.json')
            if meta.get("mapping_sha256")!=identity(load_json(mapping_path)):raise ValueError("Mapping/analyzer differs from the indexed build")
            if meta.get("engine_version")!=self.version['number'] or meta.get("lucene_version")!=self.version['lucene_version']:
                raise ValueError("Indexed build engine differs from the serving engine")
            settings=client.request("GET",f"/{name}/_settings")[name]["settings"]["index"]
            if str(settings.get("blocks",{}).get("write",False)).lower()!="true":raise ValueError("Research queries require immutable physical indexes")
            self.indexes[scope]=name;self.meta[scope]=meta
        if len(hashes)!=1:raise ValueError("Snippet/context aliases refer to different builds")
        self.build_hash=hashes.pop()
        self.corpus_id=self.meta["snippets"]["corpus_id"]
        self.coverage=self.meta["snippets"].get("selection_coverage")
        self.execution_code_hash=identity({name:file_hash(ROOT/'src/radiotalk'/name) for name in ('common.py','client.py','query.py','search.py')})

    def query_body(self,query,scope,*,start=None,end=None,filters=None):
        patterns=validate_query(query,self.policy)
        index=self.indexes[scope]
        guard_expansions(self.client,index,patterns,self.policy["limits"]["max_expanded_terms_per_wildcard"])
        clauses=[{"term":{"corpus_id":self.corpus_id}}]
        filters=filters or {}
        allowed={"callsigns":"callsign","states":"state","cities":"city","show_names":"show_name",
                 "speaker_scope_ids":"speaker_scope_id" if scope=="snippets" else "speaker_scope_ids"}
        if set(filters)-set(allowed)-{"show_name_missing"}:raise ValueError("Unsupported metadata filter")
        if filters.get("show_name_missing") and filters.get("show_names"):raise ValueError("Contradictory show filters")
        for key,field in allowed.items():
            if key in filters:
                values=filters[key]
                if not isinstance(values,list) or not values or any(not isinstance(v,str) or not v for v in values):raise ValueError("Filters require nonempty string arrays")
                clauses.append({"terms":{field:values}})
        if "show_name_missing" in filters:
            if not isinstance(filters["show_name_missing"],bool):raise ValueError("show_name_missing must be Boolean")
            clauses.append({"term":{"show_name_missing":filters["show_name_missing"]}})
        if start:clauses.append({"range":{"segment_start_time":{"gte":iso_ns(parse_time(start))}}})
        if end:clauses.append({"range":{"max_snippet_start_time" if scope=="context" else "segment_start_time":{"lt":iso_ns(parse_time(end))}}})
        if start and end and parse_time(start)>=parse_time(end):raise ValueError("Start must precede end")
        return {"bool":{"must":[{"query_string":{"query":query,**self.policy["query_string"]}}],"filter":clauses}}

    def search(self,query,scope,*,limit=10,start=None,end=None,filters=None,breakdowns=False,interval="hour"):
        if scope not in self.indexes or not 0<=limit<=100 or interval not in ("hour","day","week"):raise ValueError("Invalid scope, interval, or excerpt limit")
        dsl=self.query_body(query,scope,start=start,end=end,filters=filters)
        body={"query":dsl,"size":limit,"track_total_hits":True,"sort":[{"segment_start_time":"asc"},{"id":"asc"}],
              "highlight":{"type":"unified","encoder":"html","fields":{"content":{"fragment_size":180,"number_of_fragments":2}}},
              "aggs":{"timeline":{"date_histogram":{"field":"segment_start_time","fixed_interval":"1h","time_zone":"UTC","min_doc_count":0}}}}
        if interval!="hour":
            body['aggs']['timeline']['date_histogram'].pop('fixed_interval')
            body['aggs']['timeline']['date_histogram']['calendar_interval']=interval
        if scope=="context":body["aggs"]["constituent_snippets"]={"sum":{"field":"snippet_count"}}
        response=successful(self.client.request("POST",f"/{self.indexes[scope]}/_search?allow_partial_search_results=false",body,retry=True))
        result={"scope":scope,"matching_document_count":response["hits"]["total"]["value"],"query":query,"physical_index":self.indexes[scope],
                "corpus_id":self.corpus_id,"build_hash":self.build_hash,"timeline_unit":"matching_documents",
                "execution_code_hash":self.execution_code_hash,"source_selection_coverage":self.coverage,"timeline_interval":interval,
                "timeline":response["aggregations"]["timeline"]["buckets"],"excerpts":response["hits"]["hits"]}
        if scope=="context":result["snippets_in_matching_contexts_count"]=int(response["aggregations"]["constituent_snippets"]["value"])
        if scope=="context":
            result['excluded_partial_contexts_count']=self.partial_contexts(dsl,start,end)
        if self.coverage and (start or end):
            result['requested_bounds_within_source_selection']=(not start or parse_time(start)>=parse_time(self.coverage[0])) and (not end or parse_time(end)<=parse_time(self.coverage[1]))
        if breakdowns:
            result["breakdowns"]={field:self.buckets(scope,dsl,field) for field in ("callsign","show_name","state","city")}
        return result

    def partial_contexts(self,dsl,start,end):
        if not start and not end:return 0
        # This is a coverage/boundary diagnostic with no text condition.
        metadata=[x for x in dsl['bool']['filter'] if 'range' not in x]
        full=[x for x in dsl['bool']['filter'] if 'range' in x]
        overlap=[]
        if start:overlap.append({'range':{'max_snippet_start_time':{'gte':iso_ns(parse_time(start))}}})
        if end:overlap.append({'range':{'segment_start_time':{'lt':iso_ns(parse_time(end))}}})
        response=successful(self.client.request('POST','/'+self.indexes['context']+'/_count',
            {'query':{'bool':{'filter':metadata+overlap,'must_not':[{'bool':{'filter':full}}]}}},retry=True))
        return response['count']

    def buckets(self,scope,dsl,field):
        buckets=[];after=None
        while True:
            composite={"size":1000,"sources":[{field:{"terms":{"field":field,"missing_bucket":True}}}]}
            if after:composite["after"]=after
            response=successful(self.client.request("POST",f"/{self.indexes[scope]}/_search?allow_partial_search_results=false",
                {"size":0,"track_total_hits":True,"query":dsl,"aggs":{"groups":{"composite":composite}}},retry=True))
            group=response["aggregations"]["groups"]
            buckets.extend(group["buckets"])
            if not group.get("buckets") or not group.get("after_key"):return buckets
            after=group["after_key"]

    @contextmanager
    def pages(self,scope,dsl):
        keep=self.client.config["request"]["pit_keep_alive"]
        created=self.client.request("POST",f"/{self.indexes[scope]}/_search/point_in_time?keep_alive={keep}")
        state={"id":created["pit_id"]}
        def iterate():
            after=None;seen=0;expected=None
            while True:
                body={"pit":{"id":state["id"],"keep_alive":keep},"query":dsl,"size":self.client.config["request"]["page_size"],
                      "track_total_hits":True,"sort":[{"segment_start_time":"asc"},{"id":"asc"}]}
                if after:body["search_after"]=after
                response=successful(self.client.request("POST","/_search?allow_partial_search_results=false",body,retry=True))
                state["id"]=response.get("pit_id",state["id"])
                total=response["hits"]["total"]["value"]
                if expected is None:expected=total
                if expected!=total:raise RuntimeError("PIT population changed")
                hits=response["hits"]["hits"]
                if not hits:
                    if seen!=expected:raise RuntimeError("Incomplete document enumeration")
                    return
                seen+=len(hits)
                yield hits
                after=hits[-1]["sort"]
        try:
            yield iterate()
        finally:
            self.client.request("DELETE","/_search/point_in_time",{"pit_id":[state["id"]]})

    def measurements(self,definitions):
        if not definitions or len(definitions)>self.policy["limits"]["max_measurements"]:raise ValueError("Invalid measurement count")
        targets=[];ids=set()
        for value in definitions:
            if value["id"] in ids:raise ValueError("Duplicate measurement ID")
            ids.add(value["id"])
            kind,text=value["type"],value["text"]
            if kind not in self.policy["supported_measurements"] or not text or utf16_length(text)>512:raise ValueError("Invalid measurement")
            if kind=="prefix" and not re.fullmatch(r"[A-Za-z0-9]{2,}",text):raise ValueError("Prefix measurement must be an ASCII letter/digit literal of at least two characters")
            response=self.client.request("POST",f"/{self.indexes['snippets']}/_analyze",{"analyzer":self.policy["analyzer"],"text":text},retry=True)
            analyzed=response["tokens"]
            if not analyzed or len(analyzed)>16 or (kind in ("term","prefix") and len(analyzed)!=1):raise ValueError("Target analyzes to an unsupported token sequence")
            if [x["position"] for x in analyzed]!=list(range(len(analyzed))):raise ValueError("Target is not a linear consecutive token sequence")
            targets.append({**value,"tokens":[x["token"] for x in analyzed]})
        return targets

    def occurrences(self,query,scope,definitions,*,start=None,end=None,filters=None):
        targets=self.measurements(definitions)
        dsl=self.query_body(query,scope,start=start,end=end,filters=filters)
        totals={target["id"]:0 for target in targets}
        constituent={target["id"]:0 for target in targets}
        processed=0;members_count=0
        batch_size=self.client.config["request"]["termvector_batch_size"]
        with self.pages(scope,dsl) as pages:
            for page in pages:
                for offset in range(0,len(page),batch_size):
                    batch=page[offset:offset+batch_size]
                    response=self.client.request("POST",f"/{self.indexes[scope]}/_mtermvectors?realtime=false",
                        {"ids":[hit["_id"] for hit in batch],"parameters":{"fields":["content"],"positions":True,"offsets":True,
                         "payloads":False,"term_statistics":False,"field_statistics":False}},retry=True)
                    vectors=response.get("docs",[])
                    if len(vectors)!=len(batch):raise RuntimeError("Term-vector response count mismatch")
                    by_id={vector.get("_id"):vector for vector in vectors}
                    if len(by_id)!=len(batch) or set(by_id)!={hit["_id"] for hit in batch}:
                        raise RuntimeError("Term-vector identity mismatch")
                    for hit in batch:
                        vector=by_id[hit["_id"]]
                        source=hit["_source"]
                        if utf16_length(source["content"])>self.policy["limits"]["max_analysis_input_utf16_units"]:
                            raise ValueError("Oversized source text: count is incomplete")
                        tokens=vector_tokens(vector)
                        for target in targets:totals[target["id"]]+=count_spans(tokens,target)
                        if scope=="context":
                            members=source["members"]
                            members_count+=len(members)
                            for member in members:
                                local=[t for t in tokens if member["start_offset"]<=t["start_offset"] and t["end_offset"]<=member["end_offset"]]
                                for target in targets:constituent[target["id"]]+=count_spans(local,target)
                        processed+=1
        result={"status":"complete","processed_matching_documents":processed,"measurements":targets,
                "occurrence_counts":{ "matching_snippets" if scope=="snippets" else "matching_contexts":totals},"build_hash":self.build_hash,"execution_code_hash":self.execution_code_hash}
        if scope=="context":
            result["occurrence_counts"]["snippets_in_matching_contexts"]=constituent
            result["snippets_in_matching_contexts_count"]=members_count
        return result

    def source_snippets(self,context_id):
        context=self.client.request("GET",f"/{self.indexes['context']}/_doc/{context_id}")["_source"]
        docs=self.client.request("POST",f"/{self.indexes['snippets']}/_mget",{"ids":context["snippet_ids"]})["docs"]
        indexed={doc["_id"]:doc for doc in docs if doc.get("found")}
        if len(indexed)!=len(context["snippet_ids"]):raise RuntimeError("Missing source snippet")
        return [indexed[doc_id]["_source"] for doc_id in context["snippet_ids"]]

    def expand(self,snippet_id,seconds_before=60,seconds_after=60):
        if not 0<=seconds_before<=300 or not 0<=seconds_after<=300:raise ValueError("Expansion limit is 300 seconds")
        snippet=self.client.request("GET",f"/{self.indexes['snippets']}/_doc/{snippet_id}")["_source"]
        lower=parse_time(snippet["segment_start_time"])-seconds_before*10**9
        upper=parse_time(snippet["segment_end_time"])+seconds_after*10**9
        dsl={"bool":{"filter":[{"term":{"parent_audio_id":snippet["parent_audio_id"]}},
             {"term":{"source_object_sha256":snippet["source_object_sha256"]}},{"term":{"callsign":snippet["callsign"]}},
             {"range":{"segment_start_time":{"gte":iso_ns(max(0,lower)),"lt":iso_ns(upper)}}}]}}
        snippets=[]
        with self.pages("snippets",dsl) as pages:
            for page in pages:
                snippets.extend({**hit["_source"],"expanded_only":hit["_id"]!=snippet_id} for hit in page)
        return {"unit":"display_only","affects_counts":False,"requested_start":iso_ns(max(0,lower)),"requested_end":iso_ns(upper),"snippets":snippets}
