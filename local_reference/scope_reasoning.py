"""Reviewed whole-question meaning contracts. No arbitrary SQL or model tool IDs."""
import re
from semantic_intent import norm, explicit_domains
CAP="legacy:capacity_bottlenecks"
DEMAND="legacy:weekly_demand_plan"
STOCK="legacy:stockout_risk_by_store"
SUP="legacy:highest_risk_suppliers"
EVENT="logistics:observed_task_performance"
VAR="logistics:modeled_high_contract_variability"
EXPOSURE="logistics:inventory_item_transport_exposure"
WINDOW="logistics:pickup_window_performance"
REPL="legacy:replenishment_allocation_analysis"
# A canonical request is independently authorized and previewed. Full matches
# prevent dropping filters, IDs, week, requested measures, or a second clause.
ALIASES=[
 (r"(?:can (?:we|our supply chain|our network) meet (?:our )?(?:projected|forecast) demand(?: (?:with|given) (?:our |the )?(?:available )?capacity)?|(?:is|will) (?:our |the )?available capacity (?:be )?(?:enough|sufficient) (?:for|to meet) (?:our )?(?:projected|forecast) demand)","Review demand and capacity",[DEMAND,CAP]),
 (r"(?:how (?:could|would|do) supplier disruptions? (?:affect|impact) (?:our )?inventory|(?:review|compare) supplier risk and inventory risk)","Review supplier risk and inventory risk",[SUP,STOCK]),
 (r"(?:compare|contrast) (?:the )?(?:observed )?pickup and delivery elapsed times?","Compare pickup and delivery elapsed time",[EVENT,EVENT]),
 (r"(?:which|what) carrier contracts have the highest modeled transit variability","Show highest modeled transit variability",[VAR]),
 (r"(?:what is|show|report|give me) (?:our |the )?(?:average|mean) (pickup|delivery) elapsed time",None,[EVENT]),
 (r"(?:how (?:would|could|does)) severe transit variability (?:affect|impact) (?:our )?inventory planning","Review inventory item transport exposure under severe stress",[EXPOSURE]),
 (r"(?:compare|contrast) (?:our |the )?baseline and severe stress (?:transportation|transit) scenarios","Compare baseline and severe stress transit variability",[VAR,VAR]),
 (r"(?:how (?:does|would|will) high demand growth (?:affect|impact) (?:our )?long term capacity(?: planning)?)",None,[]),
]
# Explicit numerators/denominators; never substitute elapsed time for pickup on-time.
WINDOW_PATTERN=r"(?:what (?:percentage|percent|fraction|share) of pickups (?:occurred|were completed|were) (?:within|inside) (?:their |the )?(?:scheduled|recorded) window[s]?|(?:show|report) (?:the )?(?:pickup window performance|within window pickup rate)|what fraction of evaluable pickup windows were met)"
def reviewed(q):
    if not isinstance(q,str) or any(c in q for c in ";\n\r"):return None
    n=norm(q)
    if re.fullmatch(WINDOW_PATTERN,n):return dict(kind="window",tools=[WINDOW],metric="within_window_pct_of_evaluable")
    for pat,canonical,keys in ALIASES:
        m=re.fullmatch(pat,n)
        if not m:continue
        if not keys:return dict(kind="catalog",tool="legacy:ltcp_throughput_analysis",aliases=["annual throughput","long term throughput","optimized annual throughput"],required=["annual_projected_demand","annual_feasible_throughput","annual_unmet_demand"],scenario_growth=True)
        if keys==[EVENT]:canonical="Show observed elapsed time for "+m[1]+"s" if m[1]=="pickup" else "Show observed elapsed time for deliveries"
        return dict(kind="alias",canonical=canonical,tools=keys)
    # Requests explicitly asking WHICH item/product is not an allocation total.
    if re.fullmatch(r"(?:which|what) (?:products|items|skus) (?:require|need) replenishment",n):
        return dict(kind="catalog",tool="legacy:replenishment_priority_analysis",aliases=["replenishment priorities","priority replenishment","reorder priorities"],required=[],item_identity=True)
    if re.fullmatch(r"(?:which|what) suppliers have (?:the )?lowest reliability",n):
        return dict(kind="catalog",tool="legacy:supplier_reliability_analysis",aliases=["least reliable suppliers","lowest reliability","supplier reliability"],required=["reliability_pct"])
    if re.fullmatch(r"how (?:are|is) (?:our )?logistics operations performing",n):
        return dict(kind="clarify",text="Which logistics performance do you want to assess: observed pickup/delivery elapsed times, evaluable pickup-window performance, modeled carrier transit variability, or a transportation optimization case? They use separate populations.")
    return None

def exact_tools(turn,expected):
    if turn.get("status")!="Answered":return False
    actual=[x["key"] for x in turn.get("components",[])] if turn.get("cross_domain") else turn.get("selected_tool_keys",[])
    return sorted(actual)==sorted(expected)

def workflow_alias(q):
    # Harmless planning aliases only. Raw and canonical policy decisions are
    # independent. A blocked original remains blocked; no auto-bypass.
    if not isinstance(q,str) or any(c in q for c in ";\r\n"):return None
    n=norm(q)
    m=re.fullmatch(r"(?:could you |can you |please )?(?:create|build|design|draft|prepare|set up) (?:a |an )?(?:read only )?workflow (?:to|for) (?:review|analyze|assess|compare) (.+)",n)
    if not m:return None
    body=m[1]
    allowed={"demand":"demand","weekly demand":"demand","demand planning":"demand","inventory risk":"inventory risk",
             "stockout risk":"inventory risk","capacity bottlenecks":"capacity bottlenecks","resource bottlenecks":"capacity bottlenecks",
             "supplier risk":"supplier risk","supplier reliability":"supplier reliability","modeled transit variability":"modeled transit variability"}
    parts=re.split(r"\s+and\s+|\s+alongside\s+",body)
    if not 2<=len(parts)<=3 or any(p not in allowed for p in parts):return None
    vals=[allowed[p] for p in parts]
    if len(vals)!=len(set(vals)):return None
    return "Plan a review of "+" and ".join(vals)
