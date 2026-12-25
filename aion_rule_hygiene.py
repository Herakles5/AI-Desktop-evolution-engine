#!/usr/bin/env python3
"""Rule hygiene: domain taxonomy, dedupe, diversity budgets."""
from __future__ import annotations
import hashlib, json, os, re
from collections import defaultdict

BASE=os.path.dirname(os.path.abspath(__file__))
MEMORY=os.path.join(BASE,'ai_memory.json')
DOMAINS={
 'core':[r'axiom\s*0',r'sovereign',r'mentor',r'tobias',r'cosmos protection'],
 'safety':[r'verification',r'contradiction',r'drift',r'watchdog',r'backup',r'safe'],
 'learning':[r'learn',r'feedback',r'novelty',r'episode',r'reflection',r'confidence',r'self-model'],
 'social':[r'user',r'tobias',r'communicat',r'preference',r'dialog'],
 'engineering':[r'ring buffer',r'numa',r'cache line',r'latency',r'ipc',r'gpu',r'cuda',r'socket',r'dma',r'throughput'],
}
BUDGET={'core':5,'safety':10,'learning':15,'social':10,'engineering':12,'other':8}

def domain_of(rule:str)->str:
    l=rule.lower()
    for d, pats in DOMAINS.items():
        if any(re.search(p,l) for p in pats): return d
    return 'other'

def norm(rule:str)->str:
    return re.sub(r'\s+',' ',rule.strip().lower())

def sig(rule:str)->str:
    # rough similarity signature
    l=norm(rule)
    l=re.sub(r'\b\d+(?:\.\d+)?\s*(ms|us|µs|ns|gb/s|mb/s|kb|mb|%)\b','<n>',l)
    l=re.sub(r'\b0x[0-9a-f]+\b','<h>',l)
    l=re.sub(r'[^a-z0-9<>\s]',' ',l)
    words=[w for w in l.split() if len(w)>2]
    return ' '.join(words[:18])

def prune_rules(rules:list[str])->dict:
    seen_exact=set(); seen_sig=set(); kept=[]; archived=[]
    buckets=defaultdict(list)
    for r in rules:
        if not isinstance(r,str) or not r.strip(): continue
        n=norm(r); s=sig(r)
        if n in seen_exact or s in seen_sig:
            archived.append({'rule':r,'reason':'duplicate_or_near_duplicate'}); continue
        seen_exact.add(n); seen_sig.add(s)
        buckets[domain_of(r)].append(r)
    # enforce budgets, keep most recent in each domain
    for d,items in buckets.items():
        b=BUDGET.get(d,8)
        for r in items[-b:]: kept.append((d,r))
        for r in items[:-b]: archived.append({'rule':r,'reason':f'domain_budget_{d}'})
    # preserve original order for kept where possible
    order={norm(r):i for i,r in enumerate(rules)}
    kept_rules=[r for _,r in sorted(kept,key=lambda x:order.get(norm(x[1]),10**9))]
    # ensure core rules first
    core=[r for r in kept_rules if domain_of(r)=='core']
    rest=[r for r in kept_rules if domain_of(r)!='core']
    final=core+rest
    return {'kept':final,'archived':archived,'counts':{d:len([1 for _,r in kept if d==_d]) for _d in set([d for d,_ in kept])}}

def apply_to_memory():
    d=json.load(open(MEMORY,'r',encoding='utf-8'))
    rules=d.get('learned_rules',[])
    res=prune_rules(rules)
    d['learned_rules']=res['kept']
    arch=d.get('archived_rules',[]) or []
    for a in res['archived'][-500:]:
        arch.append({'rule':a['rule'],'reason':a['reason'],'archived_at':'rule_hygiene'})
    d['archived_rules']=arch[-2000:]
    tmp=MEMORY+'.tmp'
    json.dump(d,open(tmp,'w',encoding='utf-8'),ensure_ascii=False,indent=2)
    os.replace(tmp,MEMORY)
    return {'before':len(rules),'after':len(res['kept']),'archived':len(res['archived'])}

if __name__=='__main__':
    print(json.dumps(apply_to_memory(), ensure_ascii=False))
