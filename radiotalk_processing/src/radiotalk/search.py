"""Pinned-snapshot searches and exact positional occurrence counts; no web framework."""
from collections import defaultdict
from contextlib import contextmanager
import re
from urllib.parse import quote
from jsonschema import Draft202012Validator
from radiotalk.metrics import Metrics, matching_spans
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
        if any(not all(type(t.get(key)) is int for key in ("position","start_offset","end_offset")) or t["position"]<0 or not 0<=t["start_offset"]<t["end_offset"] for t in raw):
            raise RuntimeError("Missing/invalid term-vector positions or offsets")
        if entry["term_freq"]!=len(raw):raise RuntimeError("Truncated term-vector token positions")
        tokens.extend({"term":term,**item} for item in raw)
    tokens.sort(key=lambda t:t["position"])
    if len({t["position"] for t in tokens})!=len(tokens):raise RuntimeError("Token graphs are not supported")
    return tokens


def count_spans(tokens,target):
    return sum(1 for _ in matching_spans(tokens, target))


class SearchBackend:
    def __init__(self,client, *, pinned=None):
        self.client=client
        self.version=client.version()["version"]
        self.policy=load_json(ROOT/client.config["policies"]["query"])
        if pinned is None and 'monthly_collection' in client.config:
            self._load_collection(client.config['monthly_collection'])
            self._set_execution_hash()
            return
        aliases=[client.config["indexes"][k] for k in ("snippets_alias","context_alias")]
        resolved = None if pinned else client.request("GET",f"/_alias/{','.join(aliases)}")
        self.indexes={}
        hashes=set()
        self.meta={}
        self.index_uuids={}
        for scope,alias in zip(("snippets","context"),aliases):
            names = [pinned[scope]] if pinned else [name for name,data in resolved.items() if alias in data["aliases"]]
            if len(names)!=1:raise ValueError("Each alias must resolve to one immutable index")
            name=names[0]
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
                raise ValueError("Invalid physical index name")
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
            self.index_uuids[scope]=settings["uuid"]
        if len(hashes)!=1:raise ValueError("Snippet/context aliases refer to different builds")
        self.build_hash=hashes.pop()
        self.corpus_id=self.meta["snippets"]["corpus_id"]
        self.coverage=self.meta["snippets"].get("selection_coverage")
        self._set_execution_hash()

    def _load_collection(self, collection):
        members = collection['months']
        if not members or len({m['source_sha256'] for m in members}) != len(members):
            raise ValueError('Monthly collection requires distinct source archives')
        self.corpus_id = collection['corpus_id']
        self.build_hash = identity(collection)
        self.coverage = None  # monthly filenames do not establish UTC coverage
        self.indexes = {}
        self.index_uuids = {}
        self.corpus_ids = []
        self.meta = {scope: {'input_manifest_sha256': self.build_hash, 'months': {}}
                     for scope in ('snippets', 'context')}
        names = defaultdict(list)
        for member in members:
            backend = SearchBackend(self.client, pinned=member['indexes'])
            if backend.build_hash != member['build_hash'] or backend.index_uuids != member['index_uuids']:
                raise ValueError(f"Monthly snapshot changed: {member['month']}")
            self.corpus_ids.append(backend.corpus_id)
            for scope, name in backend.indexes.items():
                if name in self.index_uuids:
                    raise ValueError('Duplicate physical index in monthly collection')
                self.index_uuids[name] = backend.index_uuids[scope]
                names[scope].append(name)
                self.meta[scope]['months'][member['month']] = {**member, 'indexed_metadata': backend.meta[scope]}
        self.indexes = {scope: ','.join(indexes) for scope, indexes in names.items()}

    def _set_execution_hash(self):
        self.execution_code_hash=identity({name:file_hash(ROOT/'radiotalk_processing/src/radiotalk'/name) for name in ('common.py','client.py','query.py','search.py','metrics.py','analysis.py','events.py')})

    def query_body(self,query,scope,*,start=None,end=None,filters=None):
        if scope not in self.indexes:raise ValueError("Invalid scope")
        for bound in (start, end):
            if bound is not None:
                if not isinstance(bound, str):raise ValueError("Time bounds must be ISO timestamp strings")
                parse_time(bound)
        if start is not None and end is not None and parse_time(start)>=parse_time(end):
            raise ValueError("Start must precede end")
        patterns=validate_query(query,self.policy)
        index=self.indexes[scope]
        guard_expansions(self.client,index,patterns,self.policy["limits"]["max_expanded_terms_per_wildcard"])
        clauses = ([{"terms": {"corpus_id": self.corpus_ids}}] if hasattr(self, 'corpus_ids')
                   else [{"term": {"corpus_id": self.corpus_id}}])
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
                "timeline":response["aggregations"]["timeline"]["buckets"],"excerpts":response["hits"]["hits"],"query_dsl":dsl}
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
    def pages(self,scope,dsl, *, source_fields=None):
        keep=self.client.config["request"]["pit_keep_alive"]
        created=self.client.request("POST",f"/{self.indexes[scope]}/_search/point_in_time?keep_alive={keep}&allow_partial_pit_creation=false")
        state={"id":created["pit_id"]}
        def iterate():
            after=None;seen=0;expected=None
            while True:
                body={"pit":{"id":state["id"],"keep_alive":keep},"query":dsl,"size":self.client.config["request"]["page_size"],
                      "track_total_hits":True,"sort":[{"segment_start_time":"asc"},{"id":"asc"}]}
                if source_fields is not None:
                    body["_source"] = source_fields
                    body["track_total_hits"] = expected is None
                if after:body["search_after"]=after
                response=successful(self.client.request("POST","/_search?allow_partial_search_results=false",body,retry=True))
                state["id"]=response.get("pit_id",state["id"])
                total = response["hits"]["total"]["value"] if body["track_total_hits"] else expected
                if total is None:raise RuntimeError("Missing exact PIT population")
                if expected is None:expected=total
                if expected!=total:raise RuntimeError("PIT population changed")
                hits=response["hits"]["hits"]
                if not hits:
                    if seen!=expected:raise RuntimeError("Incomplete document enumeration")
                    return
                seen+=len(hits)
                if seen>expected or hits[-1]["sort"]==after:raise RuntimeError("Repeated or excess PIT page")
                yield hits
                after=hits[-1]["sort"]
        try:
            yield iterate()
        finally:
            self.client.request("DELETE","/_search/point_in_time",{"pit_id":[state["id"]]})

    def measurements(self,definitions):
        if not definitions or len(definitions)>self.policy["limits"]["max_measurements"]:raise ValueError("Invalid measurement count")
        schema=load_json(ROOT/'schemas/event_query.schema.json')['properties']['measurements']
        Draft202012Validator(schema).validate(definitions)
        targets=[];ids=set()
        for value in definitions:
            if value["id"] in ids:raise ValueError("Duplicate measurement ID")
            ids.add(value["id"])
            kind,text=value["type"],value["text"]
            if kind not in self.policy["supported_measurements"] or not text or utf16_length(text)>512:raise ValueError("Invalid measurement")
            if kind=="prefix" and not re.fullmatch(r"[A-Za-z0-9]{2,}",text):raise ValueError("Prefix measurement must be an ASCII letter/digit literal of at least two characters")
            response=self.client.request("POST",f"/{self.indexes['snippets'].split(',')[0]}/_analyze",{"analyzer":self.policy["analyzer"],"text":text},retry=True)
            analyzed=response["tokens"]
            if not analyzed or len(analyzed)>16 or (kind in ("term","prefix") and len(analyzed)!=1):raise ValueError("Target analyzes to an unsupported token sequence")
            if [x["position"] for x in analyzed]!=list(range(len(analyzed))):raise ValueError("Target is not a linear consecutive token sequence")
            targets.append({**value,"tokens":[x["token"] for x in analyzed]})
        return targets

    def _term_vectors(self, scope, batch):
        groups = defaultdict(list)
        physical = self.indexes[scope].split(',')
        for hit in batch:
            index = hit.get('_index', physical[0])
            if index not in physical:
                raise RuntimeError('Unexpected index in search hit')
            groups[index].append(hit['_id'])
        by_id = {}
        for index, ids in groups.items():
            response = self.client.request('POST', f'/{index}/_mtermvectors?realtime=false',
                {'ids': ids, 'parameters': {'fields': ['content'], 'positions': True, 'offsets': True,
                 'payloads': False, 'term_statistics': False, 'field_statistics': False}}, retry=True)
            vectors = response.get('docs', [])
            if len(vectors) != len(ids):
                raise RuntimeError('Term-vector response count mismatch')
            entries = {vector.get('_id'): vector for vector in vectors}
            if len(entries) != len(ids) or set(entries) != set(ids) or by_id.keys() & entries.keys():
                raise RuntimeError('Term-vector identity mismatch')
            by_id.update(entries)
        return by_id

    def occurrences(self,query,scope,definitions,*,start=None,end=None,filters=None,aggregations=False,interval="hour"):
        targets=self.measurements(definitions)
        dsl=self.query_body(query,scope,start=start,end=end,filters=filters)
        totals={target["id"]:0 for target in targets}
        constituent={target["id"]:0 for target in targets}
        processed=0;members_count=0;pages_count=0
        count_scope="matching_snippets" if scope=="snippets" else "matching_contexts"
        metrics={name:{target["id"]:Metrics(interval,"occurrences") for target in targets}
                 for name in ([count_scope,"snippets_in_matching_contexts"] if scope=="context" else [count_scope])} if aggregations else {}
        member_metrics=Metrics(interval,"constituent_snippets") if aggregations and scope=="context" else None
        batch_size=self.client.config["request"]["termvector_batch_size"]
        with self.pages(scope,dsl) as pages:
            for page in pages:
                pages_count+=1
                for offset in range(0,len(page),batch_size):
                    batch=page[offset:offset+batch_size]
                    by_id = self._term_vectors(scope, batch)
                    for hit in batch:
                        vector=by_id[hit["_id"]]
                        source=hit["_source"]
                        source_units=utf16_length(source["content"])
                        if source_units>self.policy["limits"]["max_analysis_input_utf16_units"]:
                            raise ValueError("Oversized source text: count is incomplete")
                        tokens=vector_tokens(vector)
                        if not tokens:raise RuntimeError("Missing token evidence for a positive query hit")
                        if any(t["end_offset"]>source_units for t in tokens):
                            raise RuntimeError("Term-vector offset exceeds source text")
                        members=source.get("members",[]) if scope=="context" else []
                        owners={}
                        if scope=="context":
                            if len(members)!=source["snippet_count"] or len({m["snippet_id"] for m in members})!=len(members):
                                raise RuntimeError("Invalid context membership")
                            for token in tokens:
                                candidates=[i for i,m in enumerate(members) if m["start_offset"]<=token["start_offset"] and token["end_offset"]<=m["end_offset"]]
                                if len(candidates)!=1:raise RuntimeError("Token has ambiguous/missing source ownership")
                                owners[token["position"]]=candidates[0]
                        for target in targets:
                            for first,last in matching_spans(tokens,target):
                                totals[target["id"]]+=1
                                if aggregations:
                                    owner=source if scope=="snippets" else {**source,**members[owners[first["position"]]]}
                                    metrics[count_scope][target["id"]].add(owner)
                        if scope=="context":
                            members_count+=len(members)
                            for i,member in enumerate(members):
                                local=[t for t in tokens if owners[t["position"]]==i]
                                owner={**source,**member}
                                if member_metrics is not None:member_metrics.add(owner)
                                for target in targets:
                                    count=count_spans(local,target)
                                    constituent[target["id"]]+=count
                                    if aggregations and count:metrics["snippets_in_matching_contexts"][target["id"]].add(owner,count)
                        processed+=1
        result={"status":"complete","processed_matching_documents":processed,"completed_pages":pages_count,"measurements":targets,
                "occurrence_counts":{ "matching_snippets" if scope=="snippets" else "matching_contexts":totals},"build_hash":self.build_hash,"execution_code_hash":self.execution_code_hash}
        if scope=="context":
            result["occurrence_counts"]["snippets_in_matching_contexts"]=constituent
            result["snippets_in_matching_contexts_count"]=members_count
        if aggregations:
            result["occurrence_aggregations"]={scope:{key:value.result() for key,value in series.items()} for scope,series in metrics.items()}
            if member_metrics is not None:result["constituent_aggregations"]=member_metrics.result()
        return result

    def _get_source(self, scope, doc_id, physical_index=None):
        indexes = self.indexes[scope]
        if physical_index is not None:
            if physical_index not in indexes.split(','):
                raise RuntimeError('Document index is outside the pinned snapshot')
            indexes = physical_index
        if ',' not in indexes:
            hit = self.client.request('GET', f"/{indexes}/_doc/{quote(doc_id, safe='')}")
        else:
            result = successful(self.client.request('POST', f'/{indexes}/_search?allow_partial_search_results=false',
                {'query': {'ids': {'values': [doc_id]}}, 'size': 1, 'track_total_hits': True}, retry=True))
            if result['hits']['total']['value'] != 1:
                raise RuntimeError('Document missing or duplicated in the monthly collection')
            hit = result['hits']['hits'][0]
        return hit['_source'], hit.get('_index', indexes)

    def source_snippets(self,context_id, physical_index=None):
        context, index = self._get_source('context', context_id, physical_index)
        snippet_index = self.indexes['snippets'].split(',')[self.indexes['context'].split(',').index(index)]
        docs=self.client.request("POST",f"/{snippet_index}/_mget",{"ids":context["snippet_ids"]})["docs"]
        indexed={doc["_id"]:doc for doc in docs if doc.get("found")}
        if len(indexed)!=len(context["snippet_ids"]):raise RuntimeError("Missing source snippet")
        return [indexed[doc_id]["_source"] for doc_id in context["snippet_ids"]]

    def expand(self,snippet_id,seconds_before=60,seconds_after=60):
        if not 0<=seconds_before<=300 or not 0<=seconds_after<=300:raise ValueError("Expansion limit is 300 seconds")
        snippet, _ = self._get_source("snippets", snippet_id)
        lower=parse_time(snippet["segment_start_time"])-seconds_before*10**9
        upper=parse_time(snippet["segment_end_time"])+seconds_after*10**9
        dsl={"bool":{"filter":[{"term":{"parent_audio_id":snippet["parent_audio_id"]}},
             {"term":{"source_object_sha256":snippet["source_object_sha256"]}},{"term":{"callsign":snippet["callsign"]}},
             {"range":{"segment_start_time":{"gte":iso_ns(max(0,lower)),"lt":iso_ns(upper)}}}]}}
        snippets=[]
        with self.pages("snippets",dsl) as pages:
            for page in pages:
                snippets.extend({**hit["_source"],"expanded_only":hit["_id"]!=snippet_id} for hit in page)
        return {"unit":"display_only","affects_counts":False,"requested_start":iso_ns(max(0,lower)),"requested_end":iso_ns(upper),
                "selection":"snippet_start_in_requested_interval_same_capture_parent", "same_parent_only":True,
                "available_start":min((r["segment_start_time"] for r in snippets),default=None),
                "available_end":max((r["segment_end_time"] for r in snippets),default=None),"snippets":snippets}
