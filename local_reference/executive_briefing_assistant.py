"""Explicit executive briefing from current verified evidence; no autonomous operations."""
import copy
import corrective_action_assistant as action
import relevance_panel as panel
import scope_assistant as scope

impact=action.impact
rca=action.rca
exceptions=action.exceptions
memory=action.memory
facts=action.facts
reporting=action.reporting
workflow=action.workflow
PLAN={"plan executive briefing","plan an executive briefing"}
SHOW={"show executive briefing","prepare executive briefing","give me an executive briefing","show the executive briefing"}
ADVICE={s+" with recommendations" for s in SHOW}
BOUNDARY=("These are separate verified planning, modeled logistics and observed event findings, not a combined network score. "
          "No causal attribution, realized financial loss, service failure or approved operational change is established.")
LABEL="Download executive briefing (.txt)"
def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    return "plan" if n in PLAN else "brief" if n in SHOW else "advice" if n in ADVICE else None

def cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(s+" ") or n.startswith(s+";") for s in PLAN|SHOW|ADVICE)

def briefing_plan(t,include_actions=False):
    try:
        if type(include_actions) is not bool or t.get("status")!="Memory" or t.get("recommendations") or t.get("decision_support"):return None
        gs=memory.verified_groups(t);p=impact.impact_plan(t)
        if not gs or p is None or len(gs)!=len(p["sections"]) or p["evidence_fingerprint"]!=memory.fingerprint(gs):return None
        a=action.action_plan(t) if include_actions else None
        if include_actions and (a is None or a["evidence_fingerprint"]!=p["evidence_fingerprint"] or len(a["sections"])!=len(gs)):return None
        identity=("component","section","tool_key","title","population","context","displayed_rows","returned_rows")
        sections=[]
        for i,(g,b) in enumerate(zip(gs,p["sections"])):
            if any(g[k]!=b[k] for k in identity):return None
            s={k:copy.deepcopy(b[k]) for k in identity}
            allowed={c["fact_id"] for c in g["facts"]}
            if len(allowed)!=len(g["facts"]):return None
            # Leading findings retain exact original order, including precision.
            # For threshold breaches, order is within that metric and population only.
            top=copy.deepcopy(b["exposures"][:2])
            s.update(area=b["area"],state=b["state"],scope_note=b["scope_note"],
                findings=top,additional_findings=len(b["exposures"])-len(top),coverage=copy.deepcopy(b["coverage"]),
                limitation=b["limit"],missing_evidence=b["missing_evidence"])
            if any(not x["dependencies"] or not set(x["dependencies"])<=allowed for x in top):return None
            if include_actions:
                r=a["sections"][i]
                if any(g[k]!=r[k] for k in identity):return None
                # One representative review per section; preserve exact ties
                # without claiming any one record is uniquely highest.
                reviews=copy.deepcopy(r["actions"][:1])
                if any(not x["dependencies"] or not set(x["dependencies"])<=allowed for x in reviews):return None
                s.update(reviews=reviews,additional_reviews=len(r["actions"])-len(reviews),review_note=r["coverage_note"])
            sections.append(s)
        return dict(sections=sections,include_actions=include_actions,evidence_fingerprint=memory.fingerprint(gs),boundary=BOUNDARY,
                    financial_impact="Not established",service_impact="Not established",approval_status="Not submitted",execution_status="Not executed")
    except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError,AssertionError,StopIteration,IndexError):return None

def summary_rows(p):
    rows=[]
    for s in p["sections"]:
        c=s["coverage"]
        rows.append({"Business area":s["area"],"Scope":panel.scope_text(s["context"]) if s["context"] else "Fixed planning snapshot",
                     "Assessment":s["state"],"Breaches / evaluated":f"{c['breaches']} / {c['evaluated']}" if c is not None else "Not configured",
                     "Shown / returned":f"{s['displayed_rows']} / {s['returned_rows']}"})
    return rows

def coverage_text(s):
    c=s["coverage"]
    n=f"{s['displayed_rows']} of {s['returned_rows']} returned records represented in verified evidence."
    if c is not None:n+=f" {c['evaluated']} threshold-evaluated; {c['unavailable']} unavailable; {c['not_shown']} unshown."
    if s["additional_findings"]:n+=f" {s['additional_findings']} additional verified findings not included in this concise briefing."
    return n

def brief_text(t):
    mode=request(t.get("question"))
    if mode not in {"brief","advice"}:return None
    p=briefing_plan(t,mode=="advice")
    if p is None or p!=t.get("executive_briefing"):return None
    lines=["SUPPLY CHAIN EXECUTIVE BRIEFING",""]
    for s in p["sections"]:
        lines.extend([s["area"],s["state"],s["scope_note"],coverage_text(s)])
        lines.extend(x["text"] for x in s["findings"])
        lines.append(s["limitation"])
        lines.append("Evidence needed to quantify impact: "+s["missing_evidence"])
        if p["include_actions"]:
            for a in s["reviews"]:
                lines.extend(["Suggested review: "+a["review"],"Record: "+a["record"],"Suggested review role: "+a["suggested_role"],a["signal"],*a["steps"],a["validation"]])
            if s["additional_reviews"]:lines.append(f"{s['additional_reviews']} additional review tasks; ask Show corrective action plan for the complete plan.")
            if s["review_note"]:lines.append(s["review_note"])
        lines.append("")
    lines.extend([p["boundary"],"Prepared from previous verified evidence in this local conversation."])
    data=("\n".join(reporting.clean(x) for x in lines)+"\n").encode("utf-8")
    return data if 0<len(data)<=256000 else None

def active_brief(c):
    with c.lock:
        if c.closed or not c.turns or c.pending_workflow is not None or c.draft is not None or c._has_pending() or not c._has_anchor():return None
        return brief_text(c.turns[-1])

class ExecutiveBriefingController(action.CorrectiveActionController):
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            mode=request(q)
            if mode is None and not cue(q):return super().ask(q)
            if not self.scope._policy(q):return super().ask(q)
            before=self.counters()
            if mode=="plan":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending():
                    t=self._message(q,"Complete or cancel the pending review first.","brief_pending")
                elif not self.scope._policy("Plan corrective action review"):
                    t=self._message(q,"The approved planning review cannot be authorized.","brief_unavailable")
                else:
                    t=super().ask("Plan corrective action review")
                    panel.require(self.turns[-1]==t,"Briefing proposal history mismatch")
                    last=self.turns[-1]
                    if t["status"]=="Clarification" and t.get("action_review_proposed") is True and rca.review_contract(self.pending_workflow) and t.get("workflow_proposal")==self.pending_workflow:
                        last["question"]=q
                        last["briefing_proposed"]=True
                        last["response"]+="\n\nAfter Run workflow, ask Show executive briefing."
                        t=copy.deepcopy(last)
                    elif t["status"] not in {"Blocked","Failed"}:
                        self._forget_workflow_context()
                        last.clear();last.update(panel.dialogue_view(q,"The approved planning review could not be prepared.","brief_unavailable",status="Clarification"))
                        t=copy.deepcopy(last)
            elif mode in {"brief","advice"}:
                if self.pending_workflow is not None or self.draft is not None or self._has_pending() or not self._has_anchor():
                    t=self._message(q,"Complete a verified analysis or confirmed workflow first. Try Plan executive briefing, then Run workflow.","brief_missing")
                elif not self.scope._policy("Show business impact"):
                    t=self._message(q,"The current evidence cannot be reverified.","brief_missing")
                else:
                    t=super().ask("Show business impact")
                    panel.require(self.turns[-1]==t,"Briefing replay history mismatch")
                    last=self.turns[-1]
                    if t["status"] not in {"Blocked","Failed"}:
                        p=impact.impact_plan(last)
                        b=briefing_plan(last,mode=="advice") if p is not None and p==t.get("business_impact") else None
                        if b is None:
                            last.clear();last.update(panel.dialogue_view(q,"No complete verified evidence is available for this briefing.","brief_missing",status="Clarification"))
                        else:
                            last["question"]=q;last.pop("business_impact",None)
                            last["executive_briefing"]=b
                            last["response"]="Here is the executive briefing for the current verified evidence."
                        t=copy.deepcopy(last)
            else:t=self._message(q,"Run an approved analysis for the requested scope first. Then ask Show executive briefing. No extra filter was silently removed.","brief_scope")
            panel.require(self.counters()==before,"Briefing proposal or replay unexpectedly executed data")
            return t

def start_controller(root,config):
    return ExecutiveBriefingController(reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_turn(st,t):
    if not t.get("executive_briefing"):return action.render_turn(st,t)
    with st.chat_message("user"):st.text(t["question"])
    with st.chat_message("assistant"):
        mode=request(t["question"])
        p=briefing_plan(t,mode=="advice")
        if mode not in {"brief","advice"} or p is None or p!=t["executive_briefing"]:
            st.caption("Briefing evidence could not be reverified. Run an approved analysis again.")
            return
        st.markdown("**Executive intelligence briefing**")
        st.table(summary_rows(p))
        for s in p["sections"]:
            st.markdown(panel.safe_md("**"+s["area"]+"**"))
            for x in s["findings"]:st.write(x["text"])
            if not s["findings"]:st.write(s["state"]+".")
            st.caption(coverage_text(s));st.caption(s["scope_note"]);st.caption(s["limitation"])
            st.caption("Evidence needed to quantify impact: "+s["missing_evidence"])
        if p["include_actions"]:
            st.markdown("**Suggested executive review actions**")
            for s in p["sections"]:
                for a in s["reviews"]:
                    st.write(a["review"]+" — "+a["record"])
                    st.write(a["signal"])
                    st.caption("Suggested review role: "+a["suggested_role"])
                    for x in a["steps"]:st.write(x)
                    st.caption(a["validation"])
                if s["additional_reviews"]:st.caption(f"{s['additional_reviews']} additional review tasks. Ask Show corrective action plan for the complete plan.")
                if s["review_note"]:st.caption(s["review_note"])
        st.caption(p["boundary"])

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question or request an executive briefing after a verified analysis.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 22 Cell 7, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
