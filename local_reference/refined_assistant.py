"""Final additive conversational layer. Original governed runtime still executes every read."""
import copy,re
import executive_briefing_assistant as original
import relevance_panel as panel
import semantic_intent as intent24
import topic_memory as history
import scope_reasoning as routes
import metric_response as metrics
import adaptive_advice as advice
import fact_assistant as facts
import reasoning_assistant as reasoning
import memory_assistant as memory
import response_assistant as response
import cross_assistant as cross
import scope_assistant as scope

ADVICE={"recommend","prioritize","priority_rationale","checks","owners","benefits","decision_plan","corrective_actions"}
REPLAY={"summary","explain","sources"}
CONTROLS={"workflow_show","workflow_run","workflow_cancel","scope_reply","workflow_summary","briefing","root_cause","business_impact","insights"}
def n(q):return intent24.norm(q)
def previous_cue(q):
    return bool(re.search(r"\b(?:earlier|previous|discussed|findings|those|these|that|last analysis|prior analysis|recommendations|priorities|everything)\b",n(q)))
def is_explicit_advice(q,a):
    # Only user requests for advice/roles/checks/benefits, not semantic guess.
    return a in ADVICE and bool(re.search(r"\b(?:recommend\w*|suggest\w*|prioriti\w*|priority|next steps|what should|what actions|decision support plan|who|which team|which role|what team|benefits?|expected gains|corrective action|check|validate|verify)\b",n(q)))

class RefinedController(original.ExecutiveBriefingController):
    def __init__(self,base):
        super().__init__(base)
        self.topic_history=history.TopicMemory();self.topic_focus=None
    def close(self):
        with self.lock:
            self.topic_history.clear();self.topic_focus=None
            super().close()
    def _pending24(self):
        return self.pending_workflow is not None or self.draft is not None or self._has_pending()
    def _say24(self,q,text,kind,status="Clarification",meta=None):
        if status=="Clarification" and kind in {"catalog_missing","item_grain_missing","window_missing","exact_metric_required","refinement_unavailable","refinement_mismatch"}:
            self.topic_history.invalidate();self.topic_focus=None
        v=panel.dialogue_view(q,text,kind,status=status)
        if meta:v["refinement"]=copy.deepcopy(meta)
        return self.core._save(v)
    def _record24(self,t):
        if t.get("status")=="Answered":
            self.topic_focus=None
            if self.topic_history.remember(t,facts.project,self.core.service.tools):
                return t
        elif t.get("status") in ("Blocked","Failed","Clarification","Partial Evidence"):
            self.topic_history.invalidate()
        return t
    def _rename24(self,q,t):
        panel.require(self.turns[-1]==t,"Turn identity mismatch")
        # Preserve the authorized original question in protected workflow/report
        # structures; only alter display question on revised ordinary answers.
        if t["status"] not in {"Blocked","Failed"}:
            self.turns[-1]["question"]=q
        return copy.deepcopy(self.turns[-1])
    def _withhold24(self,q,t,msg):
        panel.require(self.turns[-1]==t,"Turn identity mismatch")
        self._clear_single();self._reset();self._forget_workflow_context();self.topic_history.invalidate()
        self.turns[-1].clear()
        self.turns[-1].update(panel.dialogue_view(q,msg,"refinement_mismatch",status="Partial Evidence"))
        return copy.deepcopy(self.turns[-1])
    def _present24(self,q,t,expected_metric=None):
        if t["status"]!="Answered" or t.get("workflow_execution") or t.get("executive_briefing"):return t
        groups=facts.project(t)
        if not groups or t.get("business_facts")!=groups:return t
        # Preserve explicit charts and original workflow/report semantics.
        if re.search(r"\b(?:chart|graph|plot|visuali[sz]\w*)\b",n(q)):return t
        req=metrics.requested_metric(q)
        if expected_metric and expected_metric not in req:
            # The reviewed window synonym still selects its denominator-bound KPI.
            req=(expected_metric,)
        if req and not all(any(metrics.numeric_facts(g,metric) for g in groups) for metric in req):
            return self._withhold24(q,t,"The approved result does not contain the exact requested metric. I will not substitute a different measure.")
        # Preserve cross-domain reasoning (comparison of matched rows, not totals).
        # Use a concise answer for fresh simple requests; full verified data stay
        # in session for a requested recap, explicit chart, or later analysis.
        plan=metrics.summarize(groups,q,rank=bool(re.search(r"\b(?:highest|lowest|rank\w*)\b",n(q))),force_metrics=req)
        if t.get("cross_domain"):
            assessment=reasoning.assessment(t)
            if assessment and plan:
                plan["interpretation"]=[x["text"] for x in assessment["claims"][:4]]
                plan["boundary"]=assessment["limits"]
        if plan and plan["sections"]:
            panel.require(self.turns[-1]==t,"Presentation turn mismatch")
            self.turns[-1]["refinement"]=dict(kind="facts",plan=plan,evidence_digest=history.digest(groups),question=q)
            return copy.deepcopy(self.turns[-1])
        return t
    def _catalog24(self,q,p):
        key=p["tool"];svc=self.core.service;catalog=svc.tools
        if not history.approved(key,catalog):
            return self._say24(q,"The exact analytical tool is not available in the approved catalog.","catalog_missing")
        tool=catalog[key];fields=set(tool.get("field_names",[]))
        if tool.get("required_context_filters")!=[] or not set(p["required"])<=fields:
            return self._say24(q,"The approved view does not expose every requested metric at that grain.","catalog_missing")
        if p.get("item_identity") and not fields.intersection({"product_id","item_id","unique_id","sku","sku_id"}):
            return self._say24(q,"The approved replenishment priority tool summarizes priority groups but does not expose individual product identifiers. I cannot name products from an aggregate. Ask for replenishment priorities or use the item-level planning dataset in the dashboard.","item_grain_missing")
        canonical=None
        for alias in p["aliases"]:
            if self.scope._policy(alias):
                z=svc.preview(alias)
                if z.get("status")=="Ready" and z.get("tool_keys")==[key] and z.get("context")=={}:
                    canonical=alias;break
        if not canonical:
            return self._say24(q,"I could not authorize the exact requested analytical view. No analytical query was run.","catalog_missing")
        t=super().ask(canonical)
        if t["status"]!="Answered":return self._rename24(q,t)
        if not routes.exact_tools(t,[key]):return self._withhold24(q,t,"The query did not return the exact approved metric.")
        t=self._rename24(q,t);gs=facts.project(t)
        if p.get("scenario_growth"):
            # Report only explicitly identified high/base modeled cases. Never
            # assume a row position or rename a scenario of different meaning.
            selected=[];deps=[]
            for g in gs:
                for f in g["facts"]:
                    sc=str(f["row_identity"].get("scenario") or f["row_identity"].get("demand_scenario") or f["row_identity"].get("scenario_name") or f["row_identity"].get("scenario_id") or f["row_identity"].get("growth_scenario") or "")
                    name=n(sc)
                    if not re.search(r"\b(?:high|base|baseline)\b",name):continue
                    if f["column"] in p["required"] and metrics.decimal(f["value"]) is not None:
                        selected.append(metrics.fact_line(f));deps.append(f["fact_id"])
            high=any("high" in n(x) for x in selected)
            if not high:return self._withhold24(q,t,"The verified returned LTCP records do not identify the high-growth scenario. I will not substitute another scenario.")
            plan=dict(sections=[dict(title="LTCP high/base growth scenario evidence",lines=selected[:12],coverage="Only the explicitly identified shown annual modeled scenario records are listed.",dependencies=deps)],missing=[],boundary="Annual modeled feasible throughput and unmet demand are scenario outcomes, not actual fulfillment; no capacity action is approved.")
            self.turns[-1]["refinement"]=dict(kind="facts",plan=plan,evidence_digest=history.digest(gs),question=q)
            return copy.deepcopy(self.turns[-1])
        if p.get("item_identity"):
            ids=[f for g in gs for f in g["facts"] if any(k in f["row_identity"] for k in ("product_id","item_id","unique_id","sku","sku_id"))]
            if not ids:return self._withhold24(q,t,"The returned evidence does not identify products requiring replenishment.")
        return self._present24(q,t)
    def _window24(self,q):
        key=routes.WINDOW; catalog=self.core.service.tools; before=self.counters()
        if not history.approved(key,catalog):return self._say24(q,"The approved pickup-window metric is unavailable.","window_missing")
        t=catalog[key]
        if t.get("required_context_filters")!=["scope"] or "within_window_pct_of_evaluable" not in t.get("field_names",[]):
            return self._say24(q,"The pickup-window rate contract cannot be verified.","window_missing")
        ctx={"scope":"selected_pickup_event_population"}
        try:
            options,total=self.context_page(t["tool_id"])
            encoded=panel.context_key(ctx)
            canonical=self.scoped_question(t["tool_id"],ctx) if encoded in options and options[encoded]==ctx else None
        except Exception:canonical=None
        if not canonical or not self.scope._policy(q,ctx) or not self.scope._policy(canonical,ctx):
            return self._say24(q,"Choose the approved pickup-window population before running that metric.","window_missing")
        preview=self.core.service.preview(canonical,ctx)
        panel.require(self.counters()==before,"Unexpected data read during scope discovery")
        if preview.get("status")!="Ready" or preview.get("tool_keys")!=[key] or preview.get("context")!=ctx:
            return self._say24(q,"The exact pickup-window scope could not be authorized.","window_missing")
        v=super().analyze_scope(t["tool_id"],encoded)
        if not routes.exact_tools(v,[key]) or v.get("context")!=ctx:
            return self._withhold24(q,v,"The requested pickup-window result could not be verified.")
        return self._rename24(q,v)
    def _replay24(self,q,p):
        before=self.counters()
        if self._pending24():return self._say24(q,"Please complete or cancel the pending scope or workflow first.","refinement_pending")
        ds=p["domains"];ref=p["reference"]
        if ref=="multiple" and not ds and re.search(r"\b(?:two|both)\b",n(q)):
            ds=list(dict.fromkeys(d for x in reversed(self.topic_history.records) for d in x["domains"]))[:2]
            if len(ds)<2:return self._say24(q,"I need two previously verified business areas to compare.","topic_missing")
        # Words describing new analysis without explicitly referring to prior
        # findings are not silently interpreted as history.
        if ref=="none":ref="latest"
        old_focus=copy.deepcopy(self.topic_history.focus)
        groups,msg=self.topic_history.select(ds,ref,facts.project,self.core.service.tools,self.scope._policy,p.get("scope_mentions"))
        if not groups:return self._say24(q,msg,"topic_missing")
        if old_focus!=self.topic_history.focus:self.topic_focus=None
        a=p["action"]
        if a=="entity_detail":
            req=memory.request(q)
            if req is None:return self._say24(q,"Which shown entity or metric should I inspect?","entity_detail_missing")
            plan=memory.solve(groups,req,self.topic_focus)
            self.topic_focus=plan.get("focus")
            if plan["status"]!="Memory":return self._say24(q,plan["text"],"entity_detail_missing")
            txt=plan["text"];kind="entity"
        elif a in ADVICE:
            plan=advice.build(groups,a);txt=advice.text(plan);kind="advice"
        elif a=="chart":
            plan=metrics.chart_plan(groups,q)
            if not plan:return self._say24(q,"No compatible numeric series is available for a chart of that verified evidence.","chart_missing")
            txt="Here is the chart for the selected verified result. Each series has its own unit and scope.";kind="chart"
        elif a=="sources":
            plan=[dict(title=g["title"],sources=sorted(set(str(s) for c in g["facts"] for s in c["source_datasets"])),scope=metrics.coverage(g)) for g in groups]
            txt="\n\n".join(x["title"]+": "+", ".join(x["sources"])+". "+x["scope"] for x in plan);kind="sources"
        elif a=="comparison":
            # Separate earlier snapshots can reuse fact IDs. Do not combine
            # numerical comparisons unless the two operands came from one
            # coordinated original analysis with unique IDs.
            cs=reasoning.planning_claims(groups)
            txt="\n\n".join(c["text"] for c in cs) if cs else metrics.text(metrics.summarize(groups,q))
            txt+="\n\nThese previously verified sections can be considered together as planning signals. They do not establish a matched network total, fulfillment, or causal effect. Run a coordinated analysis for a quantitative comparison."
            plan=cs;kind="comparison"
        else:
            plan=metrics.summarize(groups,q,"explain" if a=="explain" else "summary");txt=metrics.text(plan);kind="recap"
        panel.require(self.counters()==before,"Topic replay unexpectedly executed data")
        return self._say24(q,txt,"topic_"+kind,"Memory",dict(kind=kind,plan=plan,group_digests=[history.digest(g) for g in groups]))
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            allowed=self.scope._policy(q)
            if not allowed:
                self.topic_history.invalidate()
                return super().ask(q)
            p=intent24.classify(q,True)
            # Existing controls stay authoritative and preserve exact scope IDs.
            # Pending workflow/scope replies precede any conversational guessing.
            if (not self._pending24() and p["action"] in {"briefing","business_impact","root_cause","insights"}
                and self.topic_history.records and self.topic_history.active!=self.topic_history.records[-1]["sequence"]):
                return self._say24(q,"The selected earlier topic differs from the last live analytical result. Run that topic again before requesting this specific report.","report_scope_required")
            if self._pending24() or p["action"] in CONTROLS or cross.scoped_reply(q) is not None or re.match(r"^step\s+\d+\s*:",q.strip(),re.I):
                if self._pending24() and (previous_cue(q) or is_explicit_advice(q,p["action"])):
                    if p["action"] not in CONTROLS:
                        return self._say24(q,"Complete or cancel the pending analysis before requesting earlier findings or recommendations.","refinement_pending")
                return self._record24(super().ask(q))
            if p["method"]=="compound_or_unsafe" or p["action"]=="operational":
                self.topic_history.invalidate()
                self._forget_workflow_context()
                self._clear_single();self._reset()
                return self._say24(q,"I cannot authorize that compound or operational request. Please ask a read-only analytical question.","refinement_guard","Blocked")
            # Only use the model suggestion on otherwise unknown wording; it
            # cannot authorize data or manufacture a reference. Keep the
            # existing approved tool router and actual raw input check.
            if p["action"]=="clarify" and previous_cue(q):
                p=intent24.classify(q,True,self.core.service.client,self.topic_history.labels())
            a=p["action"]
            if memory.request(q) is not None:
                # Use current archive focus, including a user-selected earlier topic.
                return self._replay24(q,{**p,"action":"entity_detail","domains":[],"reference":"latest","scope_mentions":{}})
            if a in REPLAY and (previous_cue(q) or not p["domains"]) or a=="chart" and (previous_cue(q) or not p["domains"]) or a=="comparison" and p["reference"]=="multiple" and previous_cue(q) or is_explicit_advice(q,a):
                return self._replay24(q,p)
            if a=="workflow_plan":
                alias=routes.workflow_alias(q)
                if alias and self.scope._policy(alias):
                    result=super().ask(alias)
                    # No read on a draft; caller must send a separate Run workflow.
                    return self._record24(self._rename24(q,result))
                return self._record24(super().ask(q))
            selected=routes.reviewed(q)
            if selected:
                if selected["kind"]=="clarify":
                    self.topic_history.invalidate()
                    self._clear_single();self._reset()
                    return self._say24(q,selected["text"],"exact_metric_required")
                if selected["kind"]=="catalog":
                    return self._record24(self._catalog24(q,selected))
                if selected["kind"]=="window":
                    t=self._window24(q)
                    return self._record24(self._present24(q,t,selected["metric"]))
                canonical=selected["canonical"]
                if not self.scope._policy(canonical):
                    return self._say24(q,"The reviewed analytical wording could not be authorized. Please choose an approved metric and scope.","refinement_unavailable")
                t=super().ask(canonical)
                if t["status"]=="Answered" and not routes.exact_tools(t,selected["tools"]):
                    return self._withhold24(q,t,"The selected evidence does not match the requested analytical topics.")
                return self._record24(self._present24(q,self._rename24(q,t)))
            # Never treat a clear educational question as company data by
            # overriding the accepted intent/education controller.
            t=super().ask(q)
            if t["status"]=="Conversation" and (a=="education" or p["domains"] and a not in ("social","capabilities")):self.topic_history.invalidate()
            return self._record24(self._present24(q,t))
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            t=super().analyze_scope(tid,key,offset)
            return self._record24(t)

def start_controller(root,config):
    return RefinedController(original.reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    meta=t.get("refinement")
    if not meta:return original.render_turn(st,t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        if meta["kind"]=="facts":
            g=facts.project(t)
            if history.digest(g)!=meta["evidence_digest"]:st.write("The displayed evidence could not be reverified.");return
            st.markdown(panel.safe_md(metrics.text(meta["plan"])),unsafe_allow_html=False)
        elif meta["kind"]=="chart":
            st.markdown(panel.safe_md(t["response"]),unsafe_allow_html=False)
            import pandas as pd
            for series in meta["plan"]:
                st.write(series["title"]+" — "+series["metric"])
                st.bar_chart(pd.DataFrame({"Record":series["labels"],series["metric"]:series["values"]}).set_index("Record"))
                st.caption(series["scope"])
        else:
            st.markdown(panel.safe_md(t["response"]),unsafe_allow_html=False)

# UI below is the accepted application panel, with only controller and turn
# presentation references changed. All 12 dashboards and downloads retained.
from executive_briefing_assistant import SESSION_KEY,GENERAL,SCOPED,_START_LOCK,readable,scope_text,reporting,active_brief,LABEL

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a question, explore a different topic, or request advice when you need it.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify the Module 24 candidate, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
        return
    c=st.session_state[SESSION_KEY]
    left,right=st.columns([3,1])
    with left:st.caption("6 agents · 125 approved tools · Session-only conversation")
    with right:
        if st.button("Clear conversation",key="m18_clear"):
            try:c.close()
            finally:
                del st.session_state[SESSION_KEY]
                for k in list(st.session_state):
                    if k.startswith("m18_"):del st.session_state[k]
            st.rerun()
    mode=st.radio("Question mode",[GENERAL,SCOPED],horizontal=True,key="m18_mode")
    tid=None;key=None;offset=0;scoped_ready=False
    if mode==SCOPED:
        with st.container(border=True):
            tid=st.selectbox("Logistics analysis",[None]+sorted(c.tools),format_func=lambda x:"Choose an analysis" if x is None else readable(x),key="m18_tool")
            if tid is not None:
                try:
                    opts,total=c.context_page(tid)
                    if total>100:
                        page=st.number_input("Context page",min_value=1,max_value=(total+99)//100,value=1,step=1,key="m18_page_"+tid)
                        offset=(int(page)-1)*100;opts,total=c.context_page(tid,offset)
                    key=st.selectbox("Exact approved context",[None]+list(opts),format_func=lambda x:"Choose a scope" if x is None else scope_text(opts[x]),key="m18_context_"+tid+"_"+str(offset))
                    if key is not None:
                        question=c.scoped_question(tid,opts[key]);scoped_ready=question is not None
                        if scoped_ready:st.caption("Analysis: "+question)
                        else:st.info("No exact governed question is available for this tool. Try a different analysis.")
                    if total==0:st.info("No eligible context tuples are available.")
                except Exception:st.error("Approved contexts could not be verified.")
    for t in c.turns:render_turn(st,t)
    try:
        if mode==GENERAL:
            q=st.chat_input("Ask a question about supply chain…",max_chars=2000,key="m18_question")
            if q:
                if reporting.synthesis.workflow.intent(q)==("run",None) and c.pending_workflow is not None:
                    slot=st.empty()
                    c.progress_notify=lambda s:reporting.synthesis.render_live(st,slot,s)
                    try:t=c.ask(q)
                    finally:
                        c.progress_notify=None
                        slot.empty()
                else:
                    with st.spinner("Understanding your question…"):t=c.ask(q)
                render_turn(st,t)
        else:
            if st.button("Analyze selected scope",key="m18_analyze",disabled=not scoped_ready,type="primary"):
                with st.spinner("Analyzing the selected scope…"):t=c.analyze_scope(tid,key,offset)
                render_turn(st,t)
        if mode==GENERAL:
            reporting.render_download(st,c)
            data=active_brief(c)
            if data is not None:st.download_button(LABEL,data=data,file_name="supply_chain_executive_briefing.txt",mime="text/plain; charset=utf-8",key="m18_brief_download")
    except Exception:
        try:c.close()
        finally:
            if SESSION_KEY in st.session_state:del st.session_state[SESSION_KEY]
        st.error("The response could not be verified. Start a new local session. No operational action was executed.")
