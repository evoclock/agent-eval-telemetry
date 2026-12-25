#!/usr/bin/env python3
"""Compare independently generated dashboard files, payloads, charts and visible UI."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re


class Surface(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden=0;self.footer=0;self.text=[];self.tags=[];self.headings=[];self.heading=None
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'): self.hidden+=1
        if tag=='footer': self.footer+=1
        if tag in ('h1','h2','h3','h4'): self.heading=[tag,[]]
        if not self.hidden and not self.footer:
            self.tags.append((tag,dict(attrs)))
    def handle_endtag(self,tag):
        if tag in ('script','style'): self.hidden-=1
        if tag=='footer': self.footer-=1
        if self.heading and tag==self.heading[0]:
            self.headings.append(''.join(self.heading[1]));self.heading=None
    def handle_data(self,text):
        if not self.hidden and not self.footer:
            value=' '.join(text.split())
            if value:self.text.append(value)
            if self.heading:self.heading[1].append(text)


def payloads(text):
    payload=json.loads(text.split('const TELEMETRY=',1)[1].split(';\nwindow.__charts=',1)[0])
    raw=re.search(r'window.__charts=(\[[\s\S]*?\]);\nwindow.addEventListener',text)[1]
    charts=json.loads(raw.replace('{id:','{"id":').replace(',spec:',',"spec":').replace(',]',']'))
    return payload,charts


def differences(a,b,path='',out=None):
    out=[] if out is None else out
    if isinstance(a,(int,float)) and isinstance(b,(int,float)) and not isinstance(a,bool) and not isinstance(b,bool):
        if not math.isclose(a,b,rel_tol=1e-11,abs_tol=1e-8):out.append(path+' number')
    elif type(a)!=type(b):out.append(path+' type')
    elif isinstance(a,dict):
        if a.keys()!=b.keys():out.append(path+' keys '+str(sorted(a.keys()^b.keys())))
        for k in a.keys()&b.keys():differences(a[k],b[k],path+'/'+str(k),out)
    elif isinstance(a,list):
        if len(a)!=len(b):out.append(path+' length '+str((len(a),len(b))))
        for i,(x,y) in enumerate(zip(a,b)):differences(x,y,path+'/'+str(i),out)
    elif a!=b:out.append(path+' value')
    return out


def compare(go,python):
    result={'files':{},'passed':True}
    go_files={p.name for p in go.iterdir() if p.is_file()};py_files={p.name for p in python.iterdir() if p.is_file()}
    result['same_file_set']=go_files==py_files
    result['passed'] &= result['same_file_set']
    for name in sorted(go_files&py_files):
        a=(go/name).read_bytes();b=(python/name).read_bytes()
        check={}
        if name.endswith('.html'):
            x=Surface();y=Surface();x.feed(a.decode());y.feed(b.decode())
            check['visible_text_equal']=x.text==y.text
            check['controls_markup_equal']=x.tags==y.tags
            check['headers']=x.headings
            check['forbidden_visible_counts']={word:sum(len(re.findall(word,t,re.I)) for t in x.text+y.text) for word in ('SHAP','dumbbell','dumbell','whole story')}
            px,cx=payloads(a.decode());py,cy=payloads(b.decode())
            check['payload_differences']=differences(px,py)[:100]
            check['chart_differences']=differences(cx,cy)[:100]
            check['passed']=all([check['visible_text_equal'],check['controls_markup_equal'],not check['payload_differences'],not check['chart_differences'],not any(check['forbidden_visible_counts'].values())])
        elif name=='build-manifest.json':
            x=json.loads(a);y=json.loads(b)
            for item in ('built_at','git_sha'):x.pop(item,None);y.pop(item,None)
            check=dict(passed=x==y,ignored_volatile_fields=['built_at','git_sha'])
        else:check=dict(passed=a==b,sha256=hashlib.sha256(a).hexdigest())
        result['files'][name]=check;result['passed'] &= check['passed']
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('go',type=Path);p.add_argument('python',type=Path);p.add_argument('--report',type=Path,required=True);a=p.parse_args()
    result=compare(a.go,a.python);a.report.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2));raise SystemExit(0 if result['passed'] else 1)
