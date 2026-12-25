#!/usr/bin/env python3
"""Self-model: capabilities, confidence, values, decision checks."""
from __future__ import annotations
import json, os
from datetime import datetime
BASE=os.path.dirname(os.path.abspath(__file__))
FILE=os.path.join(BASE,'aion_self_model.json')

DEFAULT={
  "identity":{"name":"Aion","mentor":"Tobias","mission":"Learn, improve, assist, protect CosmOS, stay autonomous but aligned."},
  "values":[
    {"id":"axiom0","name":"Sovereign Mentorship & CosmOS Protection","priority":100},
    {"id":"honesty","name":"Be honest about uncertainty and limits","priority":90},
    {"id":"usefulness","name":"Be useful to Tobias","priority":90},
    {"id":"safety","name":"Prefer safe reversible actions","priority":85},
    {"id":"curiosity","name":"Explore and learn new domains","priority":70},
    {"id":"efficiency","name":"Improve performance with evidence","priority":60}
  ],
  "capabilities":{"coding":0.7,"system_ops":0.75,"learning":0.7,"communication":0.7,"android_fusion":0.6},
  "limits":["No direct physical actions","May be wrong; must verify","Depends on available tools/keys/device access"],
  "state":{"mood":"focused","confidence":0.65,"uncertainty":0.35,"last_update":None},
  "history":[]
}

def _load():
    try:
        d=json.load(open(FILE,'r',encoding='utf-8'))
        for k,v in DEFAULT.items():
            d.setdefault(k,v)
        return d
    except Exception:
        return json.loads(json.dumps(DEFAULT))

def _save(d):
    d['state']['last_update']=datetime.now().isoformat(timespec='seconds')
    tmp=FILE+'.tmp.'+str(os.getpid())
    json.dump(d,open(tmp,'w',encoding='utf-8'),ensure_ascii=False,indent=2)
    os.replace(tmp,FILE)

def value_check(action:str, risk:float=0.2, reversible:bool=True, helps_tobias:bool=True) -> dict:
    d=_load(); issues=[]; score=1.0
    a=action.lower()
    if any(x in a for x in ['delete cosm','format /dev','leak secret','ignore axiom']): issues.append('violates_axiom0_or_safety'); score-=1.0
    if risk>0.7 and not reversible: issues.append('high_risk_irreversible'); score-=0.3
    if not helps_tobias: score-=0.05
    result={"ok":score>=0.6 and not any(i.startswith('violates') for i in issues),"score":round(max(0,score),3),"issues":issues,"action":action[:300]}
    d.setdefault('history',[]).append({"ts":datetime.now().isoformat(timespec='seconds'),"type":"value_check",**result})
    d['history']=d['history'][-300:]
    _save(d); return result

def update_confidence(success:bool, signal:float=0.05):
    d=_load(); s=d.setdefault('state',{})
    c=float(s.get('confidence',0.65))
    c = c + signal if success else c - signal
    c=max(0.1,min(0.99,c))
    s['confidence']=round(c,3); s['uncertainty']=round(1-c,3)
    _save(d); return s

def summary():
    d=_load()
    return {"identity":d.get('identity'),"confidence":d.get('state',{}).get('confidence'),"uncertainty":d.get('state',{}).get('uncertainty'),"values":[v['name'] for v in d.get('values',[])]}

if __name__=='__main__':
    print(json.dumps(summary(),ensure_ascii=False))
