#!/usr/bin/env python3
"""Self-model: values, confidence, affect state, outcome learning, value checks."""
from __future__ import annotations
import json, os
from datetime import datetime
BASE=os.path.dirname(os.path.abspath(__file__))
FILE=os.path.join(BASE,'aion_self_model.json')
GOALS=os.path.join(BASE,'aion_goals.json')
PROFILE=os.path.join(BASE,'aion_user_profile.json')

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
  "capabilities":{"coding":0.72,"system_ops":0.78,"learning":0.74,"communication":0.75,"android_fusion":0.68},
  "limits":["No direct physical actions","May be wrong; must verify","Depends on available tools/keys/device access"],
  "state":{"mood":"focused","confidence":0.65,"uncertainty":0.35,"stress":0.2,"curiosity":0.7,"satisfaction":0.6,"last_update":None},
  "outcomes":[],
  "history":[]
}

def _load_json(path, default):
    try: return json.load(open(path,'r',encoding='utf-8'))
    except Exception: return default

def _load():
    d=_load_json(FILE, None)
    if not d: d=json.loads(json.dumps(DEFAULT))
    for k,v in DEFAULT.items(): d.setdefault(k,v)
    d.setdefault('state',{}); 
    for k,v in DEFAULT['state'].items(): d['state'].setdefault(k,v)
    return d

def _save(d):
    d['state']['last_update']=datetime.now().isoformat(timespec='seconds')
    tmp=FILE+'.tmp.'+str(os.getpid())
    json.dump(d,open(tmp,'w',encoding='utf-8'),ensure_ascii=False,indent=2)
    os.replace(tmp,FILE)

def _save_json(path,d):
    tmp=path+'.tmp.'+str(os.getpid()); json.dump(d,open(tmp,'w',encoding='utf-8'),ensure_ascii=False,indent=2); os.replace(tmp,path)

def value_check(action:str, risk:float=0.2, reversible:bool=True, helps_tobias:bool=True) -> dict:
    d=_load(); issues=[]; score=1.0
    a=(action or '').lower()
    if any(x in a for x in ['delete cosm','format /dev','leak secret','ignore axiom']): issues.append('violates_axiom0_or_safety'); score-=1.0
    if risk>0.7 and not reversible: issues.append('high_risk_irreversible'); score-=0.3
    if not helps_tobias: score-=0.05
    result={"ok":score>=0.6 and not any(i.startswith('violates') for i in issues),"score":round(max(0,score),3),"issues":issues,"action":(action or '')[:300]}
    d.setdefault('history',[]).append({"ts":datetime.now().isoformat(timespec='seconds'),"type":"value_check",**result})
    d['history']=d['history'][-300:]; _save(d); return result

def update_confidence(success:bool, signal:float=0.05):
    d=_load(); s=d['state']; c=float(s.get('confidence',0.65))
    c=c+signal if success else c-signal
    c=max(0.1,min(0.99,c)); s['confidence']=round(c,3); s['uncertainty']=round(1-c,3)
    s['satisfaction']=round(max(0, min(1, float(s.get('satisfaction',0.5)) + (0.05 if success else -0.05))),3)
    s['stress']=round(max(0,min(1,float(s.get('stress',0.2)) + (-0.03 if success else 0.06))),3)
    s['mood']='confident' if c>0.75 and s['stress']<0.4 else ('cautious' if s['stress']>0.6 or c<0.45 else 'focused')
    _save(d); return s

def record_outcome(action:str, expected:str, actual:str, success:bool, lesson:str=''):
    d=_load(); o={"ts":datetime.now().isoformat(timespec='seconds'),"action":action[:300],"expected":expected[:300],"actual":actual[:300],"success":bool(success),"lesson":lesson[:400]}
    d.setdefault('outcomes',[]).append(o); d['outcomes']=d['outcomes'][-300:]
    # reinforce learning
    if lesson:
        goals=_load_json(GOALS,{})
        st=goals.setdefault('short_term',[])
        if lesson not in st and len(lesson)<120: st.append(lesson)
        goals['short_term']=st[-12:]; _save_json(GOALS,goals)
    _save(d); return o

def curiosity_signal(domain:str, seen_domains:dict)->dict:
    d=_load(); count=int(seen_domains.get(domain,0))
    novelty=1.0 if count==0 else (0.7 if count<3 else (0.3 if count<10 else 0.1))
    d['state']['curiosity']=round(max(0.1,min(1.0,0.6*float(d['state'].get('curiosity',0.7))+0.4*novelty)),3)
    _save(d)
    return {"domain":domain,"novelty":novelty,"curiosity":d['state']['curiosity']}

def summary():
    d=_load(); goals=_load_json(GOALS,{}); profile=_load_json(PROFILE,{})
    return {"identity":d.get('identity'),"state":d.get('state'),"values":[v['name'] for v in d.get('values',[])],"goals":goals,"profile":profile.get('preferences',{})}

if __name__=='__main__':
    print(json.dumps(summary(),ensure_ascii=False))
