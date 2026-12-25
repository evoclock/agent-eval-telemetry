#!/usr/bin/env python3
"""Standard-library-only Chrome DevTools verification; no JS build or Node tooling."""
import argparse
import base64
import contextlib
import http.server
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import threading
import time
import urllib.request

class WebSocket:
    def __init__(self, url):
        from urllib.parse import urlsplit
        u = urlsplit(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f'GET {u.path} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        response = b''
        while not response.endswith(b'\r\n\r\n'):
            response += self.sock.recv(1)
        if b' 101 ' not in response.split(b'\r\n', 1)[0]:
            raise RuntimeError('DevTools websocket handshake rejected')
    def read(self, size):
        out = b''
        while len(out) < size:
            block = self.sock.recv(size - len(out))
            if not block:
                raise RuntimeError('DevTools websocket closed')
            out += block
        return out
    def send(self, value):
        data = json.dumps(value).encode()
        mask = os.urandom(4)
        n = len(data)
        header = bytes([0x81, 0x80 | n]) if n < 126 else bytes([0x81, 0x80 | 126]) + struct.pack('!H', n) if n < 65536 else bytes([0x81, 0x80 | 127]) + struct.pack('!Q', n)
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
    def receive(self):
        while True:
            a, b = self.read(2)
            n = b & 127
            if n == 126: n = struct.unpack('!H', self.read(2))[0]
            if n == 127: n = struct.unpack('!Q', self.read(8))[0]
            mask = self.read(4) if b & 128 else None
            data = self.read(n)
            if mask: data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
            if a & 15 == 8: raise RuntimeError('DevTools websocket closed')
            if a & 15 == 1: return json.loads(data)

class CDP:
    def __init__(self, url):
        self.ws = WebSocket(url)
        self.n = 0
        self.errors = []
        self.external = set()
    def call(self, method, params=None):
        self.n += 1
        ident = self.n
        self.ws.send({'id': ident, 'method': method, 'params': params or {}})
        while True:
            msg = self.ws.receive()
            event, p = msg.get('method'), msg.get('params', {})
            if event == 'Runtime.exceptionThrown': self.errors.append(p.get('exceptionDetails', {}).get('text', 'exception'))
            if event == 'Log.entryAdded' and p.get('entry', {}).get('level') == 'error': self.errors.append(p['entry'].get('text', 'console error'))
            if event == 'Runtime.consoleAPICalled' and p.get('type') == 'error': self.errors.append('console.error')
            if event == 'Network.requestWillBeSent':
                url = p['request']['url']
                if not url.startswith(('http://127.0.0.1:', 'data:', 'blob:')): self.external.add(url.split('?')[0])
            if msg.get('id') == ident:
                if 'error' in msg: raise RuntimeError(msg['error'])
                return msg.get('result', {})
    def evaluate(self, js):
        result = self.call('Runtime.evaluate', {'expression': js, 'returnByValue': True, 'awaitPromise': True})
        if 'exceptionDetails' in result: raise RuntimeError(result['exceptionDetails'].get('text', 'evaluation exception'))
        return result.get('result', {}).get('value')
    def wait(self, predicate, seconds=60):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                if self.evaluate(predicate): return
            except RuntimeError:
                pass  # Navigation can replace the execution context between commands.
            time.sleep(.1)
        raise RuntimeError('Browser predicate timed out: ' + predicate)
    def screenshot(self, path, full=True):
        metrics = self.call('Page.getLayoutMetrics')['cssContentSize']
        params = {'format': 'png', 'captureBeyondViewport': full}
        if full: params['clip'] = {'x': 0, 'y': 0, 'width': 1440, 'height': min(metrics['height'], 30000), 'scale': 1}
        path.write_bytes(base64.b64decode(self.call('Page.captureScreenshot', params)['data']))

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        if self.path == '/favicon.ico':
            self.send_response(204); self.end_headers(); return
        return super().do_GET()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--profile', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    args.profile.mkdir(parents=True, exist_ok=True)
    handler = lambda *a, **kw: QuietHandler(*a, directory=str(args.site.resolve()), **kw)
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    chrome = subprocess.Popen(['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '--headless=new', '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0', '--user-data-dir='+str(args.profile.resolve()), '--window-size=1440,1100', 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    evidence = {'checks': [], 'screenshots': [], 'js_errors': [], 'external_requests': []}
    try:
        port_file = args.profile / 'DevToolsActivePort'
        for _ in range(300):
            if port_file.exists(): break
            if chrome.poll() is not None: raise RuntimeError('Chrome exited before DevTools opened')
            time.sleep(.1)
        port = int(port_file.read_text().splitlines()[0])
        request = urllib.request.Request(f'http://127.0.0.1:{port}/json/new?about:blank', method='PUT')
        target = json.load(urllib.request.urlopen(request))
        c = CDP(target['webSocketDebuggerUrl'])
        for domain in ['Page', 'Runtime', 'Log', 'Network']: c.call(domain+'.enable')
        c.call('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
        root = f'http://127.0.0.1:{server.server_port}/'
        def navigate(path):
            c.call('Page.navigate', {'url': root+path})
            c.wait("!!document.documentElement && document.documentElement.dataset.chartsReady==='true'")
            c.wait("[...document.querySelectorAll('[data-chart-state]')].every(e=>['rendered','empty'].includes(e.dataset.chartState))")
            errors = c.evaluate('window.__chartErrors') or []
            if errors: raise RuntimeError('Chart errors: '+json.dumps(errors))
        def shot(name, full=True):
            c.screenshot(args.out/name, full)
            evidence['screenshots'].append(str(args.out/name))
        navigate('index.html')
        evidence['session_count'] = c.evaluate('TELEMETRY.session_index.length')
        evidence['trace_count'] = c.evaluate('TELEMETRY.traces.length')
        evidence['chart_count'] = c.evaluate("document.querySelectorAll('[data-chart-state=rendered]').length")
        c.evaluate("document.getElementById('slice-harness').selectedIndex=1;document.getElementById('slice-harness').dispatchEvent(new Event('change'))")
        assert c.evaluate("Number(document.getElementById('kpi-sessions').textContent)===TELEMETRY.session_index.filter(s=>s.harness===document.getElementById('slice-harness').value).length")
        evidence['checks'].append('Harness slice recomputes KPI / charts / tables')
        for control,field in [('slice-model','model'),('slice-effort','reasoning_effort')]:
            c.evaluate("document.getElementById('slice-reset').click();document.getElementById('"+control+"').selectedIndex=1;document.getElementById('"+control+"').dispatchEvent(new Event('change'))")
            assert c.evaluate("Number(document.getElementById('kpi-sessions').textContent)===TELEMETRY.session_index.filter(s=>s."+field+"===document.getElementById('"+control+"').value).length")
        evidence['checks'].append('Model and effort slices recompute KPI counts')
        c.evaluate("document.getElementById('time-range').value='custom';document.getElementById('time-from').value='2099-01-01';document.getElementById('time-range').dispatchEvent(new Event('change'))")
        assert c.evaluate("document.getElementById('kpi-sessions').textContent==='0' && document.getElementById('trace-count').textContent==='0 shown'")
        evidence['checks'].append('Empty custom date slice clears active traces')
        c.evaluate("document.getElementById('slice-reset').click()")
        # Test text geometry, not merely the presence of a label string.
        evidence['route_label_bounds'] = c.evaluate("(()=>{const e=document.getElementById('chart-routes'),b=e.getBoundingClientRect();return [...e.querySelectorAll('svg text')].filter(t=>t.textContent.trim()).map(t=>{const r=t.getBoundingClientRect();return {text:t.textContent,left:r.left-b.left,right:r.right-b.left,width:b.width}})})()")
        assert all(x['left'] >= -1 and x['right'] <= x['width']+1 for x in evidence['route_label_bounds']), 'Route axis labels clip'
        evidence['checks'].append('All route SVG labels inside chart bounds')
        assert c.evaluate("document.querySelector('.card.chart-beeswarm').textContent.includes('Tool-failure rate')")
        evidence['checks'].append('Continuous swarm legend rendered')
        evidence['swarm_geometry'] = c.evaluate("(()=>{const dots=[...document.querySelectorAll('#chart-beeswarm svg circle')].map(e=>e.getBoundingClientRect()).filter(r=>r.width>0&&r.width<10);let gap=Infinity;for(let i=0;i<dots.length;i++)for(let j=0;j<i;j++){const a=dots[i],b=dots[j];gap=Math.min(gap,Math.hypot(a.x+a.width/2-b.x-b.width/2,a.y+a.height/2-b.y-b.height/2)-(a.width+b.width)/2);}return {circles:dots.length,minimum_edge_gap_px:Number.isFinite(gap)?gap:null}})()")
        assert evidence['swarm_geometry']['circles'] > 100, 'Dense swarm points absent'
        assert evidence['swarm_geometry']['minimum_edge_gap_px'] >= -.1, 'Rendered swarm circles overlap'
        evidence['checks'].append('Rendered swarm circles are non-overlapping in browser pixels')
        assert c.evaluate("document.querySelector('header h1').textContent==='Agent Eval & Telemetry' && document.querySelector('.intro h2').textContent==='Agent observatory'")
        assert c.evaluate("document.querySelector('header img').getBoundingClientRect().height>=64")
        assert c.evaluate("document.querySelector('.explorer').getBoundingClientRect().top < document.getElementById('chart-beeswarm').getBoundingClientRect().top")
        assert c.evaluate("document.querySelector('a.results-link').textContent==='Full FAULTLINE results →'")
        assert c.evaluate("window.__charts.find(c=>c.id==='chart-beeswarm').spec.guides.fill.direction==='horizontal'")
        assert c.evaluate("[...document.querySelectorAll('#chart-routes svg text')].filter(t=>t.textContent.includes(' · ')).length===0")
        evidence['checks'].append('Review layout, logo, full results link, model-only labels and horizontal colour guide')
        c.evaluate("document.getElementById('chart-routes').scrollIntoView({block:'center'})")
        bars = c.evaluate("[...document.querySelectorAll('#chart-routes svg rect')].map(e=>{const r=e.getBoundingClientRect();return {fill:getComputedStyle(e).fill,x:r.x,y:r.y,w:r.width,h:r.height}}).filter(r=>['rgb(188, 224, 204)','rgb(230, 214, 172)','rgb(243, 186, 158)','rgb(176, 182, 190)'].includes(r.fill)&&r.w>8&&r.h>4)")
        full_labels = set(c.evaluate("TELEMETRY.routes.map(r=>r.model+' · '+r.reasoning_effort)"))
        observed = []
        for bar in bars[:20]:
            c.call('Input.dispatchMouseEvent', {'type':'mouseMoved','x':bar['x']+bar['w']/2,'y':bar['y']+bar['h']/2})
            time.sleep(.1)
            tips = c.evaluate("[...document.querySelectorAll('#chart-routes .tooltip-text')].map(e=>e.textContent)")
            observed = [text for text in tips if text in full_labels]
            if observed: break
        assert observed, 'Route hover must show full model name and effort, not the shortened axis label'
        evidence['route_tooltip_full_labels'] = observed
        evidence['checks'].append('Route hover shows full model name and effort')
        shot('route-tooltip.png', False)
        c.call('Input.dispatchMouseEvent', {'type':'mouseMoved','x':0,'y':0})
        c.evaluate('window.scrollTo(0,0)')
        time.sleep(.1)
        shot('overview.png')
        header = c.evaluate("(()=>{const r=document.querySelector('header').getBoundingClientRect();return {x:0,y:0,width:r.width,height:r.height,scale:1}})()")
        (args.out/'header.png').write_bytes(base64.b64decode(c.call('Page.captureScreenshot', {'format':'png','clip':header})['data']))
        evidence['screenshots'].append(str(args.out/'header.png'))
        sid = c.evaluate("(TELEMETRY.traces.find(t=>t.messages.length&&t.spans.length>2&&t.spans.length<30)||TELEMETRY.traces.find(t=>t.messages.length&&t.spans.length)||TELEMETRY.traces[0]).session_id")
        navigate('faultline.html'); shot('faultline.png')
        from urllib.parse import quote
        for tab in ['mermaid', 'waterfall', 'transcript', 'labelling']:
            navigate('trace.html?tab='+tab+'&session='+quote(sid))
            if tab == 'mermaid':
                c.wait("!!document.querySelector('#mermaid-canvas svg')")
                c.evaluate("document.getElementById('mmd-zoom-fit').click()")
            if tab == 'waterfall':
                assert c.evaluate("document.querySelectorAll('.wf-row').length>0")
                c.evaluate("document.querySelector('.wf-row').click()")
                assert c.evaluate("document.getElementById('span-inspector').textContent.includes('Offset:')")
            if tab == 'transcript': assert c.evaluate("document.querySelectorAll('.msg-card').length>0")
            if tab == 'labelling':
                c.evaluate("document.getElementById('lbl-notes').value='Browser verification label';document.getElementById('btn-save-label').click()")
                assert c.evaluate("loadSavedLabels()[activeTrace.session_id].notes==='Browser verification label'")
                c.evaluate("document.getElementById('btn-copy-labels').click()")
                assert c.evaluate("document.getElementById('label-transfer').value.includes('Browser verification label')")
                c.evaluate("document.getElementById('btn-import-labels').click()")
                assert c.evaluate("document.getElementById('lbl-status').textContent.startsWith('Imported')")
                evidence['checks'].append('Manual labels save / copy / import locally')
            c.evaluate("document.querySelector('.explorer').scrollIntoView({block:'start'})")
            shot('trace-'+tab+'.png', False)
            if tab == 'mermaid':
                c.evaluate("(async()=>{mermaidMode='full';await renderMermaid(activeTrace);document.getElementById('mmd-mode-full').classList.add('active');document.getElementById('mmd-mode-compact').classList.remove('active');applyMermaidZoom(true)})()")
                assert c.evaluate("!!document.querySelector('#mermaid-canvas svg')")
                shot('trace-mermaid-full.png', False)
                evidence['checks'].append('Compact and full Mermaid modes render')
            if tab == 'transcript':
                c.evaluate("document.getElementById('transcript-search').value='NONEXISTENT_CANARY_SEARCH_123';document.getElementById('transcript-search').dispatchEvent(new Event('input',{bubbles:true}))")
                assert c.evaluate("document.querySelectorAll('.msg-card').length===0")
                evidence['checks'].append('Transcript search filters message cards')
        evidence['js_errors'] = c.errors
        evidence['external_requests'] = sorted(c.external)
        assert not c.errors, 'JS console / runtime errors observed'
        assert not c.external, 'Unexpected external requests observed'
        evidence['passed'] = True
    except Exception as exc:
        evidence['passed'] = False
        evidence['failure'] = str(exc)
        raise
    finally:
        (args.out/'browser-results.json').write_text(json.dumps(evidence, indent=2)+'\n')
        chrome.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired): chrome.wait(timeout=10)
        server.shutdown()

if __name__ == '__main__': main()
