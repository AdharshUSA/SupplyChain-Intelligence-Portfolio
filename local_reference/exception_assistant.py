"""Bounded, session-only exception detection using Cell 1 threshold contracts."""
import copy
from decimal import Decimal,localcontext
import kpi_monitoring_assistant as monitoring
import relevance_panel as panel
import scope_assistant as scope
import memory_assistant as memory

reporting=monitoring.reporting
synthesis=reporting.synthesis
workflow=synthesis.workflow
composed=synthesis.progress.composed
CANONICAL="Plan a review of capacity bottlenecks and inventory risk"
KEYS=("legacy:capacity_bottlenecks","legacy:stockout_risk_by_store")
PLAN={"plan exception scan","plan a supply chain exception scan","plan supply chain exception scan"}
DETECT={"detect supply chain exceptions","show detected exceptions","identify exceptions in this analysis","show threshold breaches"}
BOUNDARY="Planning exceptions are modeled review signals, not observed failures or an approved decision. Counts cover only evaluated shown records in each section; there is no combined risk score or network-wide clearance."
def request(q):
    if not isinstance(q,str) or any(c in q for c in (";","\n","\r")):return None
    n=scope.norm(q)
    return "plan" if n in PLAN else "detect" if n in DETECT else None

def cue(q):
    if not isinstance(q,str):return False
    n=scope.norm(q)
    return any(n.startswith(x+" ") or n.startswith(x+";") for x in PLAN|DETECT)

def scan_contract(p):
    try:
        expected=composed.compose_request(CANONICAL)
        return bool(isinstance(p,dict) and p["source"]=="composed" and isinstance(p["id"],str) and p["id"]
            and p["goal"]==expected["goal"] and p["tasks"]==expected["tasks"]
            and tuple(x["key"] for x in p["plan"])==KEYS and all(x["context"]=={} and x["question"]==task["question"] for x,task in zip(p["plan"],p["tasks"]))
            and workflow.requirements(p["plan"])==(2,0,0,0))
    except (ValueError,KeyError,TypeError,AttributeError,AssertionError):return False

def fresh_review(t,proposal):
    """Adapt only already verified fresh cross-domain facts to Cell 1's pure
    threshold evaluator. The temporary projection is never a saved turn, never
    reports replay execution, and cannot introduce facts or extra reads."""
    try:
        if not scan_contract(proposal) or not workflow.matches(t,proposal["plan"]) or workflow.intent(t["question"])!=("run",None):return None
        x=t["workflow_execution"]
        if (x["id"]!=proposal["id"] or x["goal"]!=proposal["goal"] or x["completed"] is not True
                or x["steps_confirmed"]!=2 or (x["legacy_attempts"],x["logistics_attempts"],x["model_attempts"])!=(2,0,0)):return None
        a=synthesis.anchor_from(t)
        if a is None or t.get("workflow_synthesis",{}).get("anchor")!=a:return None
        groups=memory.verified_groups(t)
        if not groups or t.get("recommendations") or t.get("decision_support"):return None
        projection=copy.deepcopy(t)
        projection.update(status="Memory",cross_mode="summary",turn_kind="cross_replay")
        # Only the input shape is adapted. All original fact IDs, exact values,
        # sources, population and scope must remain byte-for-byte equivalent.
        if memory.verified_groups(projection)!=groups:return None
        return monitoring.evaluate(projection)
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError,AssertionError):return None

def review_for(t,mode,proposal):
    if mode=="scan":return fresh_review(t,proposal)
    if mode=="replay" and proposal is None:return monitoring.evaluate(t)
    return None

def exception_report(t,mode="replay",proposal=None):
    try:
        if t.get("recommendations") or t.get("decision_support"):return None
        review=review_for(t,mode,proposal)
        if not review:return None
        groups=memory.verified_groups(t)
        if len(groups)!=len(review["sections"]):return None
        items=[]
        for s,g in zip(review["sections"],groups):
            if (s["component"],s["section"],s["tool_key"],s["context"],s["population"])!=(g["component"],g["section"],g["tool_key"],g["context"],g["population"]):return None
            entry={k:copy.deepcopy(s[k]) for k in ("component","section","title","tool_key","scope","population","context","displayed_rows","returned_rows","rule_id")}
            entry.update(not_shown=s["returned_rows"]-s["displayed_rows"],exceptions=[],counts=copy.deepcopy(s["counts"]))
            if entry["not_shown"]<0:return None
            if s["rule_id"] is None:
                entry.update(state="Threshold not configured",evaluated=None,unavailable=None)
            else:
                r=next(r for r in monitoring.RULES if r["id"]==s["rule_id"])
                count=s["counts"];evaluated=count["Above threshold"]+count["Within threshold"]
                entry.update(evaluated=evaluated,unavailable=count["Not evaluable"],criterion=r["criterion"],label=r["label"],boundary=r["boundary"])
                if evaluated+entry["unavailable"]!=entry["displayed_rows"]:return None
                allowed={c["fact_id"]:c for c in g["facts"]}
                with localcontext() as ctx:
                    ctx.prec=128
                    for row in s["rows"]:
                        if row["state"]!="Above threshold":continue
                        if len(row["dependencies"])!=1:return None
                        c=allowed.get(row["dependencies"][0])
                        if c is None or c["row_number"]!=row["row_number"] or c["column"]!=r["metric"]:return None
                        v=monitoring.valid_metric(c,r);threshold=Decimal(r["threshold"])
                        if v is None or v<=threshold or format(v,"f")!=row["value"]:return None
                        ctx.prec=max(64,len(v.as_tuple().digits),max(0,-v.as_tuple().exponent)+20)
                        excess=v-threshold
                        entry["exceptions"].append(dict(row_number=row["row_number"],identity=row["identity"],value=format(v,"f"),unit=r["unit"],excess=format(excess,"f"),
                            excess_unit="percentage points" if r["unit"]=="%" else "units",dependencies=list(row["dependencies"])))
                # No global sort or weighted risk score: order only within an
                # individual metric and source scope, preserving ties.
                entry["exceptions"].sort(key=lambda z:Decimal(z["value"]),reverse=True)
                if len(entry["exceptions"])!=count["Above threshold"]:return None
                entry["state"]="Exceptions found" if entry["exceptions"] else "No breaches among evaluated records" if evaluated else "No evaluable records"
            items.append(entry)
        return dict(mode=mode,sections=items,boundary=BOUNDARY)
    except (ValueError,KeyError,StopIteration,TypeError,ArithmeticError,AttributeError,AssertionError):return None

def table_rows(s):
    return [{"Record":x["identity"],s["label"]:x["value"]+(" %" if x["unit"]=="%" else " "+x["unit"]),
             "Threshold":s["criterion"],"Above threshold":x["excess"]+" "+x["excess_unit"]} for x in s["exceptions"]]

class ExceptionController(monitoring.MonitoringController):
    def __init__(self,base):
        super().__init__(base)
        self.scan_plan=None
    def _sync_scan(self):
        if self.scan_plan is not None and self.scan_plan!=self.pending_workflow:self.scan_plan=None
    def ask(self,q):
        with self.lock:
            panel.require(not self.closed and isinstance(q,str) and 0<len(q.strip())<=2000,"Invalid question")
            mode=request(q)
            self._sync_scan()
            if mode is None and not cue(q) and self.scan_plan is None:return super().ask(q)
            if not self.scope._policy(q):
                self.scan_plan=None
                return super().ask(q)
            before=self.counters()
            if mode=="plan":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending():
                    t=self._message(q,"Complete or cancel the pending analysis or workflow before creating an exception scan.","exception_pending")
                elif not self.scope._policy(CANONICAL):
                    t=self._message(q,"The approved exception scan cannot be authorized.","exception_unavailable")
                else:
                    t=super().ask(CANONICAL)
                    panel.require(self.turns[-1]==t,"Scan proposal history mismatch")
                    last=self.turns[-1]
                    if t["status"]=="Clarification" and scan_contract(self.pending_workflow) and t.get("workflow_proposal")==self.pending_workflow:
                        self.scan_plan=copy.deepcopy(self.pending_workflow)
                        last["question"]=q
                        last["exception_scan_proposed"]=True
                        t=copy.deepcopy(last)
                    elif t["status"] not in {"Blocked","Failed"}:
                        self._forget_workflow_context()
                        last.clear();last.update(panel.dialogue_view(q,"The exact capacity and inventory exception scan could not be prepared.","exception_unavailable",status="Clarification"))
                        t=copy.deepcopy(last)
                panel.require(self.counters()==before,"Scan proposal executed data")
                return t
            if mode=="detect":
                if self.pending_workflow is not None or self.draft is not None or self._has_pending() or not self._has_anchor():
                    t=self._message(q,"Complete a confirmed analysis first, or ask Plan exception scan and then Run workflow. No earlier unrelated results will be used.","exception_missing")
                elif not self.scope._policy("Check KPI thresholds"):
                    t=self._message(q,"The prior analysis cannot be reverified for exception detection.","exception_missing")
                else:
                    t=super().ask("Check KPI thresholds")
                    panel.require(self.turns[-1]==t,"Exception replay history mismatch")
                    last=self.turns[-1]
                    if t["status"] not in {"Blocked","Failed"}:
                        last["question"]=q
                        p=exception_report(last)
                        if p is None or monitoring.evaluate(last)!=t.get("kpi_monitoring"):
                            last.clear();last.update(panel.dialogue_view(q,"No complete verified analysis is available for this exception review.","exception_missing",status="Clarification"))
                        else:
                            last["exception_review"]=p
                            last["response"]="Here are the exceptions in your current verified analysis. No new query was run."
                        t=copy.deepcopy(last)
                panel.require(self.counters()==before,"Exception replay executed data")
                return t
            if cue(q):
                t=self._message(q,"Use the exact Plan exception scan or Detect supply chain exceptions command. Filters need their own verified analysis; I did not drop additional instructions.","exception_scope")
                panel.require(self.counters()==before,"Exception clarification executed data")
                return t
            if self.scan_plan is not None and workflow.intent(q)==("run",None):
                p=copy.deepcopy(self.scan_plan);self.scan_plan=None
                panel.require(scan_contract(p) and p==self.pending_workflow,"Exception scan plan changed")
                t=super().ask(q)
                delta=tuple(y-x for x,y in zip(before,self.counters()))
                if t["status"]=="Answered":
                    panel.require(delta==(2,0,0,0),"Unexpected confirmed scan execution")
                    result=exception_report(t,"scan",p)
                    panel.require(result is not None and self.turns[-1]==t,"Completed scan failed evidence-bound detection")
                    self.turns[-1]["exception_scan_proposal"]=p
                    self.turns[-1]["exception_review"]=result
                    t=copy.deepcopy(self.turns[-1])
                # An incomplete workflow retains its original partial or
                # withheld result; no completed scan is fabricated.
                return t
            t=super().ask(q)
            self._sync_scan()
            return t
    def analyze_scope(self,tid,key,offset=0):
        with self.lock:
            t=super().analyze_scope(tid,key,offset)
            self._sync_scan()
            return t
    def close(self):
        with self.lock:
            self.scan_plan=None
            return super().close()

def start_controller(root,config):
    return ExceptionController(reporting.synthesis.progress.composed.workflow.decision.intent.chart.start_controller(root,config))

def render_digest(st,t):
    p=t.get("exception_review")
    calc=exception_report(t,p["mode"],t.get("exception_scan_proposal")) if isinstance(p,dict) and p.get("mode") in {"scan","replay"} else None
    with st.container(border=True):
        if not calc or calc!=p or (calc["mode"]=="replay" and request(t["question"])!="detect"):
            st.caption("Exception results cannot be reverified. Run an approved analysis again.")
            return
        st.markdown("**Detected exceptions**")
        for s in calc["sections"]:
            st.markdown(panel.safe_md("**"+s["title"]+"**"))
            label=panel.scope_text(s["context"]) if s["context"] else "Fixed approved planning population"
            st.caption(label+" · "+str(s["displayed_rows"])+" of "+str(s["returned_rows"])+" returned records shown")
            st.write(s["state"])
            if s["rule_id"] is None:
                st.caption(monitoring.UNCONFIGURED)
                continue
            st.caption(f"{len(s['exceptions'])} above threshold · {s['evaluated']} evaluated · {s['unavailable']} unavailable · {s['not_shown']} returned but not shown")
            if s["exceptions"]:
                st.table(table_rows(s))
            st.caption(s["boundary"])
        st.caption(calc["boundary"])
        if calc["mode"]=="replay":st.caption("No new analytical query or model call.")

def render_turn(st,t):
    if not t.get("exception_review"):
        monitoring.render_turn(st,t)
        if t.get("exception_scan_proposed"):
            st.caption("After confirmation, the assistant checks capacity and shortage thresholds automatically using those two approved reads.")
        return
    if t["exception_review"].get("mode")=="scan":
        # Show the preserved workflow results/progress/synthesis first.
        monitoring.render_turn(st,t)
        render_digest(st,t)
    else:
        with st.chat_message("user"):st.text(t["question"])
        with st.chat_message("assistant"):render_digest(st,t)

from relevance_panel import SESSION_KEY, GENERAL, SCOPED, _START_LOCK, readable, scope_text

def render_assistant(root,config):
    import streamlit as st
    st.title("AI assistant")
    st.caption("Ask a business question, plan an exception scan, or detect exceptions in a verified analysis.")
    if SESSION_KEY not in st.session_state:
        st.info("Start a private local session. The assistant does not dispatch shipments or change planning policies.")
        if st.button("Start local assistant",key="m18_start",type="primary"):
            try:
                with st.spinner("Verifying assistant runtime and approved local sources…"):
                    with _START_LOCK:st.session_state[SESSION_KEY]=start_controller(root,config)
                st.rerun()
            except Exception as e:
                st.error("The assistant could not start. Verify Module 22 Cell 2, Ollama and the V1 Python kernel. ("+type(e).__name__+")")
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
        if mode==GENERAL:reporting.render_download(st,c)
    except Exception:
        try:c.close()
        finally:
            if SESSION_KEY in st.session_state:del st.session_state[SESSION_KEY]
        st.error("The response could not be verified. Start a new local session. No operational action was executed.")
