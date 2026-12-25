#!/usr/bin/env python3
"""Alternate checked Go/Python generators on the same live DB; verify every pair.

Branch checkout, output validation and parity comparisons are outside each timed
region. Each region covers process startup, read-only DB work, canaries, analysis,
packing, sanitisation, page rendering, asset copies and manifest writes.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import resource
import sqlite3
import statistics
import subprocess
import sys
import time


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--go-binary',type=Path,required=True);p.add_argument('--python',type=Path,required=True)
    p.add_argument('--db',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--runs',type=int,default=5)
    a=p.parse_args()
    if a.runs<5:p.error('at least five runs per generator are required')
    root=Path.cwd();out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
    go_binary=a.go_binary.resolve();python=a.python.resolve()
    if subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],text=True).strip():raise RuntimeError('Tracked worktree must be clean')
    spec=importlib.util.spec_from_file_location('parity_check',root/'scripts/check-dashboard-parity.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    db=sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True)
    db.execute('PRAGMA query_only=ON')
    version=db.execute('PRAGMA data_version').fetchone()[0]
    result=dict(runs=[],pairs=[],environment=dict(platform=platform.platform(),python=subprocess.check_output([str(python),'--version'],text=True).strip(),go=subprocess.check_output(['/opt/homebrew/bin/go','version'],text=True).strip(),cpu_count=os.cpu_count(),load_before=os.getloadavg()),timed_scope=__doc__,input_sha256={})
    for path in ['fixtures/routes/pstack_route.json','fixtures/faultline/rerun1_counts_sample.json','fixtures/canaries/sentinel_episodes.json','fixtures/sanitize_rules.json']:
        result['input_sha256'][path]=hashlib.sha256(Path(path).read_bytes()).hexdigest()
    expected_counts=None
    try:
        for i in range(a.runs):
            pair={}
            for language,branch in [('go','proto/go-letsplot-dashboard'),('python','proto/python-parity-bench')]:
                subprocess.run(['git','checkout',branch],check=True,capture_output=True,text=True)
                head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
                for path,pin in result['input_sha256'].items():
                    if hashlib.sha256(Path(path).read_bytes()).hexdigest()!=pin:raise RuntimeError('Branch inputs differ: '+path)
                if db.execute('PRAGMA data_version').fetchone()[0]!=version:raise RuntimeError('Live database changed during benchmark')
                target=out/f'{language}-{i+1:02d}'
                if target.exists():raise RuntimeError('Refusing to reuse a prior benchmark output')
                command=([str(go_binary)] if language=='go' else [str(python),'-m','agent_eval.parity_dashboard'])+['--db',str(a.db.resolve()),'--max-traces','60','--out-dir',str(target)]
                env=dict(os.environ,PYTHONPATH=str(root/'src'))
                before=resource.getrusage(resource.RUSAGE_CHILDREN);start=time.perf_counter()
                proc=subprocess.run(command,env=env,text=True,capture_output=True)
                elapsed=time.perf_counter()-start;after=resource.getrusage(resource.RUSAGE_CHILDREN)
                (out/f'{language}-{i+1:02d}.log').write_text(proc.stdout+proc.stderr)
                if proc.returncode:raise RuntimeError(f'{language} failed with exit {proc.returncode}')
                manifest=json.loads((target/'build-manifest.json').read_text())
                counts=(manifest['sessions'],manifest['tools'],manifest['newest_event'])
                if expected_counts is None:expected_counts=counts
                if counts!=expected_counts:raise RuntimeError('Dataset counts/timestamp differ across runs')
                if manifest['git_sha']!=head:raise RuntimeError('Manifest head differs from executed branch')
                record=dict(language=language,iteration=i+1,head=head,command=command,seconds=elapsed,user_seconds=after.ru_utime-before.ru_utime,system_seconds=after.ru_stime-before.ru_stime,exit_code=proc.returncode,manifest=manifest,files={p.name:p.stat().st_size for p in target.iterdir() if p.is_file()})
                result['runs'].append(record);pair[language]=target
            check=module.compare(pair['go'],pair['python']);result['pairs'].append(check)
            if not check['passed']:raise RuntimeError('Output parity failed in measured pair')
        result['summary']={}
        for language in ('go','python'):
            values=[r['seconds'] for r in result['runs'] if r['language']==language]
            result['summary'][language]=dict(runs=len(values),median_seconds=statistics.median(values),min_seconds=min(values),max_seconds=max(values),seconds=values)
        result['passed']=True
    except Exception as exc:
        result.update(passed=False,failure=str(exc));raise
    finally:
        result['environment']['load_after']=os.getloadavg()
        (out/'benchmark.json').write_text(json.dumps(result,indent=2)+'\n')
        db.close()
    print(json.dumps(result['summary'],indent=2))


if __name__=='__main__':main()
