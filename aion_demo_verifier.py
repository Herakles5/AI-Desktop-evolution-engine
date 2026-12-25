#!/usr/bin/env python3
"""Run sandbox demos safely and record results."""
from __future__ import annotations
import glob, json, os, subprocess, sys, time
from datetime import datetime
BASE=os.path.dirname(os.path.abspath(__file__))
DEMOS=os.path.join(BASE,'demos')
OUT=os.path.join(BASE,'aion_demo_verification.json')

def run_demo(path:str, timeout:int=20)->dict:
    t0=time.time()
    try:
        r=subprocess.run([sys.executable, path], cwd=BASE, capture_output=True, text=True, timeout=timeout)
        ok = r.returncode == 0
        return {
            'demo': os.path.relpath(path, BASE),
            'ok': ok,
            'returncode': r.returncode,
            'ms': int((time.time()-t0)*1000),
            'stdout_tail': (r.stdout or '')[-400:],
            'stderr_tail': (r.stderr or '')[-400:],
        }
    except subprocess.TimeoutExpired as e:
        return {'demo': os.path.relpath(path, BASE), 'ok': False, 'returncode': None, 'ms': int((time.time()-t0)*1000), 'error': f'timeout>{timeout}s', 'stdout_tail': ((e.stdout or b'')[-200:]).decode(errors='ignore') if isinstance(e.stdout,(bytes,bytearray)) else '', 'stderr_tail': ((e.stderr or b'')[-200:]).decode(errors='ignore') if isinstance(e.stderr,(bytes,bytearray)) else ''}
    except Exception as e:
        return {'demo': os.path.relpath(path, BASE), 'ok': False, 'returncode': None, 'ms': int((time.time()-t0)*1000), 'error': str(e)}

def verify_all():
    demos=sorted([p for p in glob.glob(os.path.join(DEMOS,'*.py'))])
    results=[run_demo(p) for p in demos]
    report={
        'ts': datetime.now().isoformat(timespec='seconds'),
        'total': len(results),
        'ok': sum(1 for r in results if r.get('ok')),
        'failed': sum(1 for r in results if not r.get('ok')),
        'results': results[-50:],
    }
    tmp=OUT+'.tmp'
    json.dump(report, open(tmp,'w',encoding='utf-8'), ensure_ascii=False, indent=2)
    os.replace(tmp, OUT)
    return report

if __name__=='__main__':
    r=verify_all()
    print(json.dumps({k:r[k] for k in ['ts','total','ok','failed']}, ensure_ascii=False))
