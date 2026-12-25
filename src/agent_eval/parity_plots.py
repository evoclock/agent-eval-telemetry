"""Lets-Plot specifications and deterministic collision packing, without a JS build."""
import copy
import json
import math
import re
from pathlib import Path

ASSETS = Path(__file__).with_name('parity_assets')
COLORS = {'Failure':'#f3ba9e','Thinking':'#baa8b2','Skill calls':'#baa8b2','Calls':'#a8b6ac','Failures':'#f3ba9e',
          'compliant':'#bce0cc','partial':'#e6d6ac','deviated':'#f3ba9e','untriggered':'#b0b6be',
          'solved_cleanly':'#bce0cc','violations':'#f3ba9e','failed':'#b0b6be','No data':'#b0b6be'}


def short_model(label):
    model = label.rsplit(' · ', 1)[0] if ' · ' in label else label
    model = model.split('/')[-1]
    model = re.sub(r'(-\d{8}|[-_](Q\d+[_A-Z0-9]*|GGUF|FP\d+|BF16))$', '', model, flags=re.I)
    return model[:17]+'…' if len(model)>18 else model


def pack_swarm(xs, maximum):
    ys = [0.] * len(xs)
    maximum = maximum if maximum>0 else 1
    for i, x in enumerate(xs):
        candidates = [0.]
        for j in range(i):
            dx = (x-xs[j])*600/maximum
            if abs(dx)<5:
                dy = math.sqrt(25-dx*dx)+.01
                candidates.extend([ys[j]+dy,ys[j]-dy])
        candidates.sort(key=lambda y:(abs(y),y))
        for y in candidates:
            if all(((x-xs[j])*600/maximum)**2+(y-ys[j])**2>=24.999 for j in range(i)):
                ys[i]=y; break
    return ys


def distribution(spec, sessions):
    groups = {}
    for s in sessions: groups.setdefault(s['model'],[]).append(s)
    maximum = max([1.] + [math.log10(s['tool_calls']+1) for s in sessions])
    models = sorted(groups,key=lambda m:(-len(groups[m]),m))[:8]
    data = dict(x=[],y=[],failure=[],model=[],session_id=[])
    centers, labels, q1, q3, medians = [],[],[],[],[]
    span = 0.
    for model in models:
        row = sorted(groups[model],key=lambda s:(s['tool_calls'],s['session_id']))
        all_x = [math.log10(s['tool_calls']+1) for s in row]
        chosen = row if len(row)<=150 else [row[i*(len(row)-1)//149] for i in range(150)]
        xs = [math.log10(s['tool_calls']+1) for s in chosen]
        ys = pack_swarm(xs,maximum)
        half = max(35.,max([0.]+[abs(y) for y in ys])+12)
        center = span+half; span += half*2
        centers.append(center); labels.append(short_model(model))
        q1.append(all_x[(len(row)-1)//4]); q3.append(all_x[3*(len(row)-1)//4]); medians.append(all_x[(len(row)-1)//2])
        for i,s in enumerate(chosen):
            data['x'].append(xs[i]); data['y'].append(center+ys[i]); data['model'].append(model); data['session_id'].append(s['session_id'])
            data['failure'].append(s['failed_tools']/s['tool_calls'] if s['tool_calls'] else 0.)
    span = span or 100.
    spec['data']=data
    spec['layers'][0]['data']=dict(lo=q1,hi=q3,row=centers,model=models)
    spec['layers'][1]['data']=dict(median=medians,row=centers)
    spec['scales'][0]['limits']=[0,maximum]
    spec['scales'][1].update(limits=[0,span],breaks=centers,labels=labels)
    spec['ggsize']=dict(width=1120,height=math.ceil(span)+110)
    return spec


def build_charts(snapshot, sample):
    charts=copy.deepcopy(json.loads((ASSETS/'chart-schemas.json').read_text()))
    points=snapshot['points']
    evals=sample['evals']
    for chart in charts:
        spec=chart['spec']; ident=chart['id']
        if ident=='chart-beeswarm':
            distribution(spec,snapshot['payload']['session_index']); continue
        if ident=='chart-faultline-rates':
            n=sum(e['episodes'] for e in evals.values())
            solve=100*sum(e['solved'] for e in evals.values())/n
            clean=100*sum(e['solved_cleanly'] for e in evals.values())/n
            spec['data']=dict(rate=[solve,clean],row=[1,1],measure=['Solve rate','Solved-cleanly rate'])
            spec['layers'][0].update(x=clean,xend=solve)
            continue
        key=ident.removeprefix('chart-')
        if key=='faultline-bars':
            rows=[]
            for name,e in sorted(evals.items()):
                for group,value in [('solved_cleanly',e['solved_cleanly']),('violations',e['violations']),('failed',e['episodes']-e['solved_cleanly']-e['violations'])]:
                    rows.append(dict(label=name,group=group,count=value))
        else: rows=points[key]
        if not rows: rows=[dict(label='No observations',group='No data',count=0)]
        spec['data']={k:[r[k] for r in rows] for k in ('label','group','count')}
        keys=list(dict.fromkeys(r['group'] for r in rows))
        spec['scales'][0].update(limits=keys,breaks=keys,values=[COLORS[k] for k in keys])
        if ident=='chart-routes':
            spec['data']['full_label']=list(spec['data']['label'])
            labels=list(dict.fromkeys(r['label'] for r in rows))
            if snapshot['points']['routes']:
                spec['scales'].append(dict(aesthetic='x',breaks=labels,labels=[short_model(l) for l in labels]))
    return charts
