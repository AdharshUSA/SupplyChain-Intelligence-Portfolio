"""Unified supply chain application; exact accepted component sources."""
from pathlib import Path
import hashlib,json,sys
import streamlit as st

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[1]
sys.dont_write_bytecode=True
st.set_page_config(page_title="Supply Chain Intelligence | Unified",layout="wide")
def require(ok,message):
    if not ok:raise ValueError(message)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def verified(d):
    r=Path(d["relative_path"]);p=(ROOT/r).resolve()
    require(not r.is_absolute() and not r.drive and p.is_relative_to(ROOT) and p.is_file() and sha(p)==d["sha256"],"Artifact changed")
    return p

FILES={"v1_planning_dashboard.py","v1_planning_config.json","v2_logistics_dashboard.py","v2_logistics_config.json","relevance_panel.py","relevance_ui_config.json","unified_overview.py","scope_assistant.py","chart_assistant.py","cross_assistant.py","intent_assistant.py","entity_assistant.py","fact_assistant.py","response_assistant.py","memory_assistant.py","reasoning_assistant.py","decision_assistant.py","workflow_assistant.py","composed_workflow_assistant.py","semantic_workflow_assistant.py","workflow_progress_assistant.py","workflow_synthesis_assistant.py","workflow_reporting_assistant.py","kpi_monitoring_assistant.py","exception_assistant.py","cross_domain_insight_assistant.py","root_cause_assistant.py","business_impact_assistant.py","corrective_action_assistant.py","executive_briefing_assistant.py"}
try:
    c=read(BASE/"unified_config.json")
    require(c["module"]==22 and c["cell"]==7 and c["local_only"] is True and c["automatic_approval"] is False and c["operational_execution_allowed"] is False,"Unsafe configuration")
    require(set(c["components"])==FILES and set(c["accepted_originals"])==FILES-{"executive_briefing_assistant.py"},"Component coverage")
    for name,a in c["components"].items():
        require(verified(a)==BASE/name,"Component not in stage")
        if name in c["accepted_originals"]:
            orig=verified(c["accepted_originals"][name])
            require(orig!=BASE/name and sha(orig)==a["sha256"],"Accepted source differs")
    for a in c["accepted_reports"].values():verified(a)
    # Do not import either original top-level Streamlit app.
    if str(BASE) not in sys.path:sys.path.insert(0,str(BASE))
    import v1_planning_dashboard as planning
    import v2_logistics_dashboard as logistics
    import relevance_panel as assistant
    import unified_overview as overview
    import scope_assistant as scoped
    import chart_assistant as visual
    import cross_assistant as cross
    import intent_assistant as intent
    import entity_assistant as entity
    import fact_assistant as facts
    import response_assistant as response
    import memory_assistant as memory
    import reasoning_assistant as reasoning
    import decision_assistant as decision
    import workflow_assistant as workflow
    import composed_workflow_assistant as composed
    import semantic_workflow_assistant as semantic
    import workflow_progress_assistant as progress
    import workflow_synthesis_assistant as synthesis
    import workflow_reporting_assistant as reporting
    import kpi_monitoring_assistant as monitoring
    import exception_assistant as exceptions
    import cross_domain_insight_assistant as insights
    import root_cause_assistant as diagnostics
    import business_impact_assistant as impact
    import corrective_action_assistant as actions
    import executive_briefing_assistant as briefing
    m24=read(BASE/"module24_candidate_manifest.json")
    require(m24["module"]==24 and m24["local_only"] is True and m24["operational_execution_allowed"] is False and m24["automatic_approval"] is False,"Unsafe refinement manifest")
    for name,a in m24["files"].items():require(verified(a)==BASE/name,"Refinement file mismatch")
    verified(m24["module23_completion_report"])
    import refined_assistant as refined
    require(Path(refined.__file__).resolve().parent==BASE,"Unexpected refinement path")
    for mod in (planning,logistics,assistant,overview,scoped,visual,cross,intent,entity,facts,response,memory,reasoning,decision,workflow,composed,semantic,progress,synthesis,reporting,monitoring,exceptions,insights,diagnostics,impact,actions,briefing):
        require(Path(mod.__file__).resolve().parent==BASE,"Imported unexpected component path")
    pages=["Executive overview",*planning.PAGES,*logistics.PAGES,"AI assistant"]
    require(len(pages)==len(set(pages))==12,"Unified navigation coverage")
except Exception:
    st.error("Application integrity check failed. Review Module 24 candidate validation.")
    st.stop()

st.sidebar.title("Supply Chain Intelligence")
st.sidebar.caption("Unified planning & logistics")
page=st.sidebar.radio("Navigate",pages,key="m19_unified_page")
st.sidebar.divider()
st.sidebar.caption("Read-only analysis · Local data · No operational execution")
if page=="Executive overview":
    overview.render_overview(ROOT,BASE/"v1_planning_config.json",BASE/"v2_logistics_config.json",planning,logistics)
elif page in planning.PAGES:
    planning.render_v1_planning(ROOT,BASE/"v1_planning_config.json",page)
elif page in logistics.PAGES:
    logistics.render_v2_logistics(ROOT,BASE/"v2_logistics_config.json",page)
elif page=="AI assistant":
    refined.render_assistant(ROOT,BASE/"relevance_ui_config.json")
