"""Bounded session-only archive of originally verified turns, not chat-model prose."""
import copy, hashlib, json

DOMAIN={"Demand Planning":"demand","Inventory Optimization":"inventory","Capacity Planning":"capacity",
        "Supplier Risk":"supplier","What-If Simulation":"simulation","Logistics":"logistics"}

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False,default=str).encode()).hexdigest()

def domain_of(key,catalog):
    t=catalog.get(key,{})
    return DOMAIN.get(t.get("domain")) or ("logistics" if key.startswith("logistics:") else None)

def approved(key,catalog):
    t=catalog.get(key,{})
    return (t.get("tool_key")==key and t.get("approved") is True and t.get("evidence_ready") is True
            and t.get("local_read_only") is True and t.get("cloud_execution_allowed") is False
            and t.get("operational_execution_allowed") is False and domain_of(key,catalog) is not None)

class TopicMemory:
    def __init__(self,limit=24):
        if type(limit) is not int or not 1<=limit<=50:raise ValueError("Invalid history limit")
        self.limit=limit;self.records=[];self.active=None;self.sequence=0;self.focus=[]
    def invalidate(self):self.active=None;self.focus=[]
    def clear(self):self.records.clear();self.active=None;self.sequence=0;self.focus=[]
    def labels(self):return tuple(dict.fromkeys(d for x in self.records for d in x["domains"]))
    def remember(self,t,project,catalog):
        # No partial result, dialogue, derived replay or previous recommendation
        # is promoted to a fresh verified snapshot.
        if t.get("status")!="Answered" or t.get("recommendations"):
            return False
        gs=project(t)
        if not gs or gs!=t.get("business_facts") or not all(approved(g["tool_key"],catalog) and g.get("facts") for g in gs):
            self.invalidate();return False
        if set(g["tool_key"] for g in gs)!=set(t.get("selected_tool_keys",[])):
            self.invalidate();return False
        snap=copy.deepcopy(t)
        self.sequence+=1
        entry=dict(sequence=self.sequence,question=t["question"],turn=snap,groups=copy.deepcopy(gs),
                   domains=list(dict.fromkeys(domain_of(g["tool_key"],catalog) for g in gs)),signature=digest([snap,gs]))
        self.records.append(entry);self.records=self.records[-self.limit:];self.active=entry["sequence"];self.focus=[(entry["sequence"],digest(g)) for g in gs]
        return True
    def _verified(self,x,project,catalog,policy):
        if digest([x["turn"],x["groups"]])!=x["signature"] or project(x["turn"])!=x["groups"]:return False
        if not policy(x["question"]):return False
        return all(approved(g["tool_key"],catalog) for g in x["groups"])
    def select(self,domains,reference,project,catalog,policy,mentions=None):
        if self.active is None and reference=="latest":return [],"There is no current verified analysis. Please choose a business metric first."
        mentions=mentions or {}
        out=[];seen=set();focus=[]
        def eligible(g):
            event=mentions.get("event_family_mentions",[]);sc=mentions.get("scenario_mentions",[])
            return (not event or g.get("context",{}).get("event_family") in event) and (not sc or g.get("context",{}).get("scenario_id") in sc)
        def add(x,groups):
            if not self._verified(x,project,catalog,policy):return False
            for g in groups:
                sig=digest(g)
                if sig not in seen:seen.add(sig);out.append(copy.deepcopy(g));focus.append((x["sequence"],sig))
            return True
        if reference=="latest" or not domains and reference!="multiple":
            for seq,sig in self.focus:
                x=next((x for x in self.records if x["sequence"]==seq),None)
                if x is None or not add(x,[g for g in x["groups"] if digest(g)==sig and eligible(g)]):return [],"The earlier evidence is no longer verifiable."
        else:
            wanted=list(domains) or list(dict.fromkeys(d for x in reversed(self.records) for d in x["domains"]))
            # Latest complete independently verified result for EACH named topic.
            # If multiple scopes within that topic were present, keep them separate.
            for d in wanted:
                found=False
                for x in reversed(self.records):
                    gs=[g for g in x["groups"] if domain_of(g["tool_key"],catalog)==d and eligible(g)]
                    if gs:
                        if not add(x,gs):return [],"The earlier "+d+" evidence could not be reverified."
                        found=True;break
                if not found:return [],"I do not have verified "+d+" evidence for that scope. Please analyze it first."
        if not out:return [],"No matching verified result is available."
        self.focus=focus;self.active=focus[-1][0]
        return out,""
