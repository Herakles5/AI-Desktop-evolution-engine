#!/usr/bin/env python3
"""Export/summary for Aion episodic knowledge graph (for dashboard/use)."""
import json, os, sys
from collections import Counter
BASE=os.path.dirname(os.path.abspath(__file__))
GRAPH=os.path.join(BASE,'aion_episodic_graph.json')
OUT=os.path.join(BASE,'aion_graph_summary.json')

def build_summary():
    try:
        g=json.load(open(GRAPH,'r',encoding='utf-8'))
    except Exception:
        g={"nodes":{},"edges":[]}
    nodes=g.get('nodes',{}) or {}
    edges=g.get('edges',[]) or []
    types=Counter((v.get('type') or 'unknown') for v in nodes.values())
    relations=Counter((e.get('relation') or 'unknown') for e in edges)
    top_nodes=sorted(nodes.items(), key=lambda kv: float((kv[1] or {}).get('weight',0)), reverse=True)[:15]
    summary={
        "nodes": len(nodes),
        "edges": len(edges),
        "node_types": dict(types),
        "relations": dict(relations),
        "top_nodes": [{"id":k,"type":v.get('type'),"weight":v.get('weight'),"label":v.get('label',k)} for k,v in top_nodes],
        "recent_edges": edges[-15:],
    }
    with open(OUT,'w',encoding='utf-8') as f: json.dump(summary,f,ensure_ascii=False,indent=2)
    return summary

if __name__=='__main__':
    s=build_summary()
    print(json.dumps({"nodes":s["nodes"],"edges":s["edges"],"types":s["node_types"]}, ensure_ascii=False))
