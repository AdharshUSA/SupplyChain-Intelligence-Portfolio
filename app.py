"""Cloud-portable read-only portfolio. Run: streamlit run app.py"""
from pathlib import Path
import streamlit as st
import pandas as pd
import altair as alt
from itertools import count
import portfolio_engine as engine

BASE=Path(__file__).resolve().parent
st.set_page_config(page_title="Supply Chain Intelligence",page_icon="📊",layout="wide")
st.markdown("""
<style>
[data-testid="stSidebar"] {background:#f3f6fa;}
[data-testid="stMetric"] {padding:1rem;border:1px solid #dce4ed;border-radius:12px;}
</style>
""",unsafe_allow_html=True)

@st.cache_data
def snapshot():
    return engine.load_snapshot(BASE)
try:s=snapshot()
except Exception:
    st.error("The portfolio snapshot failed its integrity check.")
    st.stop()
allviews=engine.views(s)
_element_ids=count()
st.sidebar.title("Supply Chain Intelligence")
st.sidebar.caption("Read-only analytics portfolio")
page=st.sidebar.radio("Navigate",engine.PAGES,key="portfolio_nav")
st.sidebar.divider()
st.sidebar.caption("Fixed aggregate snapshot • No operational execution")

def number(x):return None if x is None else float(engine.value(x))
def plot(rows, axis, kind="bar", cat="Label", label="Value"):
    rows=[r for r in rows if r[label] is not None]
    if not rows:return
    f=pd.DataFrame(rows)
    if not f[cat].is_unique:
        st.caption("A chart is unavailable because the shown labels are not unique.");return
    f["Numeric"]=f[label].map(number)
    if kind=="line":
        chart=alt.Chart(f).mark_line(point=True,color="#2563eb").encode(
            x=alt.X(cat+":O",sort=f[cat].tolist(),title=cat),
            y=alt.Y("Numeric:Q",title=axis,scale=alt.Scale(zero=False)),
            tooltip=[alt.Tooltip(cat+":N"),alt.Tooltip(label+":N",title=axis)])
        height=260
    else:
        chart=alt.Chart(f).mark_bar(color="#2563eb",cornerRadiusEnd=4).encode(
            x=alt.X("Numeric:Q",title=axis,scale=alt.Scale(zero=True)),
            y=alt.Y(cat+":N",sort=f[cat].tolist(),title=None),
            tooltip=[alt.Tooltip(cat+":N"),alt.Tooltip(label+":N",title=axis)])
        height=max(160,min(500,31*len(f)+35))
    st.altair_chart(chart.properties(height=height),use_container_width=True,key=f"portfolio_chart_{next(_element_ids)}")

def show_planning(v,mode="both"):
    rows=[{"Label":r["label"],"Value":r["value"]} for r in v["records"]]
    if mode in {"both","chart"}:
        if v["chart_eligible"]:
            if v["kind"]=="line":
                rows=sorted(rows,key=lambda r: float(r["Label"]))
            if v["kind"]=="bar":rows=sorted(rows,key=lambda r:(r["Value"] is not None,engine.value(r["Value"]) if r["Value"] is not None else 0),reverse=True)
            plot(rows,v["axis"],v["kind"])
        else:st.caption("Chart not available for this evidence; table remains accessible.")
    if mode in {"both","table"}:
        t=[]
        for r in v["records"]:
            row={v["label"]:r["label"],v["axis"]:engine.fmt(r["value"])}
            if "overloaded_weeks" in r:row["Overloaded weeks"]=engine.fmt(r["overloaded_weeks"])
            if "network_stage" in r:row["Network stage"]=r["network_stage"]
            t.append(row)
        st.dataframe(pd.DataFrame(t),hide_index=True,use_container_width=True,key=f"portfolio_table_{next(_element_ids)}")
    st.caption(f"Planning snapshot • {v['returned_rows']} returned aggregate records • {', '.join(v['source_datasets'])}")

def show_logistics(v,mode="both",metrics=()):
    rr=[r for r in v["records"] if not metrics or r["metric"] in metrics]
    if mode in {"both","chart"}:
        chosen=[r for r in rr if metrics or r["metric"] in v["chart_metrics"]]
        # Never plot different units on the same numerical axis.
        units=list(dict.fromkeys(r["unit"] for r in chosen))
        for unit in units:
            plot([{"Label":r["label"],"Value":r["value"]} for r in chosen if r["unit"]==unit],unit)
    if mode in {"both","table"}:
        st.dataframe(pd.DataFrame([{"KPI":r["label"],"Value":engine.fmt(r["value"]),"Unit":r["unit"],"Source":r["source"]} for r in rr]),hide_index=True,use_container_width=True,key=f"portfolio_table_{next(_element_ids)}")
    if not rr:st.info("Requested metric is not available in this scope.")
    st.caption(f"{v['scope']} • {'Observed events' if v['group']=='observed' else 'Modeled results'} • No carrier SLA or realized savings claim.")

def show_feedback(v,mode="both",metric=None):
    metric=metric or v["metrics"][0]
    if mode in {"both","chart"}:
        plot([{"Label":r["store"],"Value":r["values"][metric]} for r in v["records"]],metric.replace("_"," ").capitalize())
    if mode in {"both","table"}:
        st.dataframe(pd.DataFrame([{"Store":r["store"],**{k.replace("_"," ").title():engine.fmt(x) for k,x in r["values"].items()}} for r in v["records"]]),hide_index=True,use_container_width=True,key=f"portfolio_table_{next(_element_ids)}")
    st.caption(f"{engine.scope_text(v)} • {len(v['records'])} / {v['total_records']} returned store aggregates • Modeled exposure, not actual stockouts.")

def show_ref(k,mode,metrics):
    v=allviews[k]
    st.markdown("**"+v.get("title",v["page"])+"**")
    if k.startswith("p:"):show_planning(v,mode)
    elif k.startswith("l:"):show_logistics(v,mode,metrics)
    else:show_feedback(v,mode)

if page=="Executive overview":
    st.title("Executive overview")
    st.caption("A unified view of independent planning and logistics evidence.")
    a,b,c=st.columns(3)
    a.metric("Planning views",len(s["planning"]))
    b.metric("Logistics scopes",len(s["logistics"]))
    c.metric("Inventory feedback scopes",len(s["inventory_feedback"]))
    left,right=st.columns(2,gap="large")
    with left:
        st.subheader("Planning outlook")
        opts={v["title"]:v for v in s["planning"]}
        v=opts[st.selectbox("Planning view",list(opts),key="overview_planning")]
        st.write(engine.summary(v));show_planning(v,"chart")
    with right:
        st.subheader("Logistics performance")
        group=st.selectbox("Evidence population",["observed","scenario","case"],format_func={"observed":"Observed events","scenario":"Modeled transit","case":"Modeled optimization"}.get,key="overview_group")
        opts={v["scope"]:v for v in s["logistics"] if v["group"]==group}
        label=st.selectbox("Scope",list(opts),key="overview_scope_"+group)
        v=opts[label];st.write(engine.summary(v));show_logistics(v,"chart")
    st.caption("The original local AI application supports broader approved analytical tools and Ollama inference. This hosted edition is a portable, bounded demonstration.")
elif page in engine.PLANNING:
    st.title(page)
    st.caption("Fixed planning snapshot · Values represent returned aggregate planning records.")
    opts={v["title"]:v for v in s["planning"] if v["page"]==page}
    v=opts[st.selectbox("Analysis",list(opts),key="planning_"+page)]
    st.write(engine.summary(v));show_planning(v)
elif page in engine.LOGISTICS:
    st.title(page)
    opts={v["scope"]:v for v in s["logistics"] if v["page"]==page}
    v=opts[st.selectbox("Approved scope",list(opts),key="logistics_"+page)]
    st.write(engine.summary(v));show_logistics(v)
elif page=="Inventory & transport feedback":
    st.title(page)
    st.caption("Modeled store-level inventory exposure and coverage.")
    opts={engine.scope_text(v):v for v in s["inventory_feedback"]}
    # A distinct index preserves scopes even if their display labels are similar.
    i=st.selectbox("Scope",list(range(len(s["inventory_feedback"]))),format_func=lambda i:engine.scope_text(s["inventory_feedback"][i]),key="feedback_scope")
    v=s["inventory_feedback"][i]
    metric=st.selectbox("Metric",v["metrics"],format_func=lambda k:k.replace("_"," ").title(),key="feedback_metric")
    show_feedback(v,metric=metric)
else:
    st.title("AI assistant")
    st.info("Portfolio mode — interactive, deterministic analytics over the verified snapshot. The full conversational agent uses Ollama locally; no LLM is running on this hosted demo.")
    st.caption("Try a question, then ask for a chart, recap, or review suggestions. Read-only; results are limited to exported aggregates.")
    if "portfolio_state" not in st.session_state:
        st.session_state.portfolio_state=engine.state()
    if "portfolio_messages" not in st.session_state:
        st.session_state.portfolio_messages=[]
    if st.button("Clear conversation",key="portfolio_clear"):
        st.session_state.portfolio_state=engine.state()
        st.session_state.portfolio_messages=[]
        st.rerun()
    examples=["Which resources have the highest capacity utilization?",
              "Compare pickup and delivery elapsed times.",
              "Compare baseline and severe stress transportation scenarios.",
              "Plan a review of demand, inventory and capacity"]
    choice=st.selectbox("Example questions",["Choose an example",*examples],key="portfolio_example")
    use=st.button("Ask example",disabled=choice=="Choose an example",key="portfolio_ask_example")
    question=st.chat_input("Ask about the supply-chain snapshot…",key="portfolio_question")
    if use:question=choice
    if question:
        if len(question)>1000:
            response=engine.result("Please ask a shorter question.")
            question=question[:1000]+"…"
        else:
            response=engine.answer(question,s,st.session_state.portfolio_state)
        st.session_state.portfolio_messages.append({"question":question,"answer":response})
        st.session_state.portfolio_messages=st.session_state.portfolio_messages[-30:]
    for item in st.session_state.portfolio_messages:
        with st.chat_message("user"):st.text(item["question"])
        with st.chat_message("assistant"):
            response=item["answer"];st.write(response["text"])
            if response["display"]!="none":
                for k in response["refs"]:show_ref(k,response["display"],response["metrics"])
