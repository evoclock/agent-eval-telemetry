#!/usr/bin/env python3
"""Port presentation-only assets from an explicitly selected reviewed Go checkout.

Run only when updating parity. The Python generator does not run this tool.
Telemetry records are removed from the exported chart schemas.
"""
import argparse
import json
from pathlib import Path
import re
import shutil


def port(source, reference, destination):
    destination.mkdir(parents=True,exist_ok=True)
    for name in ['lets-plot.min.js','mermaid.min.js','flockmate-logo.svg','flockmate_palette.json','LETS-PLOT-LICENSE','MERMAID-LICENSE','THIRD_PARTY.md']:
        shutil.copy2(source/'internal/assets'/name,destination/name)
    for name in ['explorer.html','explorer.css','explorer.js','slice.js']:
        shutil.copy2(source/'internal/site'/name,destination/name)
    browser=(source/'internal/site/browser.go').read_text()
    constants={name:re.search(r'const '+name+r' = `([\s\S]*?)`',browser)[1] for name in ['sliceControls','liveTables']}
    constants['explorerHTML']=(destination/'explorer.html').read_text()
    template=(source/'internal/site/template.go').read_text().split('var pageTemplate = ',1)[1]
    page=''
    for i,part in enumerate(re.split(r'`([\s\S]*?)`',template)):
        page += part if i%2 else ''.join(constants[k] for k in re.findall(r'\b(sliceControls|liveTables|explorerHTML)\b',part))
    (destination/'page.tpl').write_text(page)
    css=(destination/'explorer.css').read_text()+re.search(r'var explorerCSS = [\s\S]*?\+ `([\s\S]*?)`',browser)[1]
    (destination/'browser.css').write_text(css)
    raw=re.search(r'window.__charts=(\[[\s\S]*?\]);\nwindow.addEventListener',reference.read_text())[1]
    charts=json.loads(raw.replace('{id:','{"id":').replace(',spec:',',"spec":').replace(',]',']'))
    wording_source=(source/'internal/plots/plots.go').read_text()+(source/'internal/plots/swarm.go').read_text()
    wording={m[0]:(m[1],m[2]) for m in re.findall(r'"(chart-[^"]+)", "([^"]+)", "([^"]+)"',wording_source)}
    for chart in charts:
        chart['title'],chart['note']=wording[chart['id']]
        spec=chart['spec'];spec['data']={}
        if chart['id']=='chart-routes':spec['scales']=spec['scales'][:1]
        if chart['id']=='chart-faultline-rates':spec['layers'][0].update(x=0,xend=0)
        if chart['id']=='chart-beeswarm':
            for layer in spec['layers']:layer.pop('data',None)
            spec['scales'][0]['limits']=[0,1]
            spec['scales'][1].update(limits=[0,100],breaks=[],labels=[])
            spec['ggsize']=dict(width=1120,height=210)
    (destination/'chart-schemas.json').write_text(json.dumps(charts,indent=2)+'\n')
    bridge=(source/'internal/sanitize/presidio.go').read_text().split('const presidioBridge = `',1)[1].rsplit('`',1)[0]
    (destination/'presidio_bridge.py').write_text(bridge)
    shutil.copy2(source/'verify_browser.py','scripts/verify-parity-browser.py')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--go-source',type=Path,required=True);p.add_argument('--reference-overview',type=Path,required=True)
    p.add_argument('--destination',type=Path,default=Path('src/agent_eval/parity_assets'))
    a=p.parse_args();port(a.go_source,a.reference_overview,a.destination)
