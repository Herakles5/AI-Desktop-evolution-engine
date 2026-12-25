#!/usr/bin/env python3
"""Episodic memory + reflection: store experiences and derive lessons."""
from __future__ import annotations
import json, os, time
from datetime import datetime
BASE=os.path.dirname(os.path.abspath(__file__))
FILE=os.path.join(BASE,'aion_episodic_memory.json')

def _load():
    try: return json.load(open(FILE,'r',encoding='utf-8'))
    except Exception: return {"episodes":[],"lessons":[]}

def _save(d):
    tmp=FILE+'.tmp.'+str(os.getpid())
    json.dump(d,open(tmp,'w',encoding='utf-8'),ensure_ascii=False,indent=2)
    os.replace(tmp,FILE)

def record_episode(situation:str, decision:str, outcome:str, success:bool, confidence:float=0.5, extra=None):
    d=_load()
    ep={"ts":datetime.now().isoformat(timespec='seconds'),"situation":situation[:500],"decision":decision[:500],"outcome":outcome[:500],"success":bool(success),"confidence":max(0.0,min(1.0,float(confidence)))}
    if extra: ep["extra"]=extra
    d.setdefault('episodes',[]).append(ep)
    d['episodes']=d['episodes'][-500:]
    # reflection: create lesson when pattern emerges
    recent=d['episodes'][-10:]
    fails=[e for e in recent if not e['success']]
    wins=[e for e in recent if e['success']]
    if len(recent)>=5:
        lesson=None
        if len(fails)>=3:
            lesson=f"When similar actions fail repeatedly, slow down, verify assumptions, and run a smaller test first. Recent failures: {len(fails)}/10."
        elif len(wins)>=4:
            lesson=f"Current strategy is working ({len(wins)}/10 successes). Keep it but still verify edge cases."
        if lesson:
            lessons=d.setdefault('lessons',[])
            if not lessons or lessons[-1].get('text')!=lesson:
                lessons.append({"ts":ep['ts'],"text":lesson})
            d['lessons']=lessons[-200:]
    _save(d); return ep

def summary():
    d=_load(); eps=d.get('episodes',[]); lessons=d.get('lessons',[])
    recent=eps[-20:]
    return {"episodes":len(eps),"lessons":len(lessons),"recent_success_rate": (sum(1 for e in recent if e.get('success'))/len(recent)) if recent else None, "last_lesson": lessons[-1] if lessons else None}

if __name__=='__main__':
    record_episode('test','try','ok',True,0.8)
    print(json.dumps(summary(),ensure_ascii=False))
