#!/usr/bin/env python3
"""Export/summary for Aion episodic knowledge graph (for dashboard/use)."""
import json, os, re
from collections import Counter, defaultdict
BASE=os.path.dirname(os.path.abspath(__file__))
GRAPH=os.path.join(BASE,'aion_episodic_graph.json')
OUT=os.path.join(BASE,'aion_graph_summary.json')

def _load_graph():
    try:
        g=json.load(open(GRAPH,'r',encoding='utf-8'))
    except Exception:
        g={"nodes":{},"edges":[]}
    g.setdefault('nodes',{}); g.setdefault('edges',[])
    return g

def build_summary():
    g=_load_graph()
    nodes=g.get('nodes',{}) or {}
    edges=g.get('edges',[]) or []
    types=Counter((v.get('type') or 'unknown') for v in nodes.values())
    relations=Counter((e.get('relation') or 'unknown') for e in edges)
    top_nodes=sorted(nodes.items(), key=lambda kv: float((kv[1] or {}).get('weight',0)), reverse=True)[:20]
    # simple clusters by type with top labels
    clusters={}
    by=defaultdict(list)
    for k,v in nodes.items():
        by[(v.get('type') or 'unknown')].append(v.get('label') or k)
    for t,labels in by.items():
        c=Counter(labels)
        clusters[t]={"count":len(labels),"top": [x for x,_ in c.most_common(8)]}
    summary={
        "nodes": len(nodes),
        "edges": len(edges),
        "node_types": dict(types),
        "relations": dict(relations),
        "clusters": clusters,
        "top_nodes": [{"id":k,"type":v.get('type'),"weight":v.get('weight'),"label":v.get('label',k)} for k,v in top_nodes],
        "recent_edges": edges[-15:],
    }
    with open(OUT,'w',encoding='utf-8') as f: json.dump(summary,f,ensure_ascii=False,indent=2)
    return summary

def search_graph(query, limit=20):
    g=_load_graph()
    q=(query or '').strip().lower()
    if not q: return []
    words=[w for w in re.split(r'\W+', q) if w]
    res=[]
    for k,v in (g.get('nodes') or {}).items():
        label=str(v.get('label') or k)
        text=(label + ' ' + json.dumps(v, ensure_ascii=False)).lower()
        score=sum(1 for w in words if w in text)
        if score>0:
            res.append({"id":k,"type":v.get('type'),"weight":v.get('weight'),"label":label,"score":score})
    res.sort(key=lambda x:(-x['score'],-float(x.get('weight') or 0)))
    return res[:limit]

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser(); ap.add_argument('--search'); ap.add_argument('--limit', type=int, default=20); args=ap.parse_args()
    if args.search:
        print(json.dumps(search_graph(args.search,args.limit), ensure_ascii=False, indent=2))
    else:
        s=build_summary()
        print(json.dumps({"nodes":s["nodes"],"edges":s["edges"],"types":s["node_types"]}, ensure_ascii=False))
