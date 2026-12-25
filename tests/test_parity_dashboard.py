"""Behavioral checks for the Python feature-equivalent dashboard prototype."""
from argparse import Namespace
import importlib.util
import shutil
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import pytest

from agent_eval.db import connect
from agent_eval.parity_dashboard import build, freshness, sentinel_replay, Sanitizer, SRI, MERMAID_SRI
from agent_eval.parity_plots import pack_swarm, short_model
from agent_eval.parity_snapshot import GUID

ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,12,25,tzinfo=timezone.utc)


def fixture(tmp_path):
    db=tmp_path/'input.db';conn=connect(db)
    conn.execute("INSERT INTO sessions(session_id,harness,model,reasoning_effort,started_at,ended_at) VALUES ('synthetic','pi','example/model-20261224','high','2026-12-24T23:00:00Z','2026-12-24T23:01:00Z')")
    conn.execute("INSERT INTO tool_calls(call_id,session_id,harness,tool_name,success,timestamp) VALUES ('t1','synthetic','pi','read',1,'2026-12-24T23:01:00Z')")
    conn.execute("INSERT INTO trace_messages(msg_id,session_id,harness,seq,role,content,timestamp) VALUES ('m1','synthetic','pi',0,'assistant',?,'2026-12-24T23:00:00Z')", ('ghp_'+'A'*40+' /Users/fakeuser/private fake.person@example.invalid This is idiotic.',))
    conn.commit();conn.close()
    return Namespace(db=str(db),out_dir=str(tmp_path/'site'),route_spec=str(ROOT/'fixtures/routes/pstack_route.json'),faultline_counts=str(ROOT/'fixtures/faultline/rerun1_counts_sample.json'),sentinels=str(ROOT/'fixtures/canaries/sentinel_episodes.json'),sanitize_rules=str(ROOT/'fixtures/sanitize_rules.json'),prev_manifest='',out_manifest='',max_traces=60,no_transcripts=False,allow_stale=False,presidio=False)


def payload(html):
    return json.loads(html.split('const TELEMETRY=',1)[1].split(';\nwindow.__charts=',1)[0])


def test_three_pages_layout_controls_and_redaction(tmp_path):
    o=fixture(tmp_path);result=build(o,now=NOW)
    assert all(c['Pass'] for c in result['checks'])
    for name in ('index.html','faultline.html','trace.html'):
        text=(Path(o.out_dir)/name).read_text()
        assert 'flockmate-logo.svg' in text and 'Agent Eval &amp; Telemetry' in text
        for forbidden in ('SHAP','dumbbell','dumbell','whole story','A clearer view','Go + Lets-Plot','ghp_'+'A'*40,'/Users/fakeuser','fake.person@example.invalid','idiotic'):
            assert forbidden not in text
        assert SRI in text
        assert len(payload(text)['traces'])==1
    overview=(Path(o.out_dir)/'index.html').read_text()
    assert '<h2>Agent observatory</h2>' in overview
    assert overview.index('class="explorer"')<overview.index('id="chart-beeswarm"')
    assert 'Full FAULTLINE results →' in overview
    assert '<h2>Per-episode results</h2>' not in overview
    assert '<h2>Per-episode results</h2>' in (Path(o.out_dir)/'faultline.html').read_text()
    for control in ('filter-search','slice-harness','slice-model','slice-effort','time-range','tab-mermaid','tab-waterfall','tab-transcript','btn-save-label','btn-import-labels'):
        assert f'id="{control}"' in overview
    assert MERMAID_SRI in overview


def test_no_transcripts_and_read_only_database(tmp_path):
    o=fixture(tmp_path);before=Path(o.db).read_bytes();o.no_transcripts=True
    build(o,now=NOW)
    assert Path(o.db).read_bytes()==before
    for name in ('index.html','faultline.html','trace.html'):
        p=payload((Path(o.out_dir)/name).read_text())
        assert p['no_transcripts'] and all(not t['messages'] for t in p['traces'])


def test_stale_blocks_before_writes_and_override_is_red(tmp_path):
    o=fixture(tmp_path)
    with pytest.raises(ValueError,match='data older than 36 hours'):build(o,now=NOW+timedelta(days=3))
    assert not Path(o.out_dir).exists()
    o.allow_stale=True;result=build(o,now=NOW+timedelta(days=3))
    assert not result['checks'][2]['Pass']
    assert 'OVERRIDDEN:' in (Path(o.out_dir)/'index.html').read_text()


def test_contamination_anywhere_in_corpus(tmp_path):
    o=fixture(tmp_path);conn=connect(o.db)
    conn.execute("INSERT INTO trace_messages(msg_id,session_id,harness,seq,role,content) VALUES ('old','not-in-detail-window','pi',0,'assistant',?)",(GUID,))
    conn.commit();conn.close()
    result=build(o,now=NOW)
    assert not result['checks'][0]['Pass']
    assert 'Canary alert' in (Path(o.out_dir)/'index.html').read_text()


def test_sentinel_drift_and_fixture_tamper(tmp_path):
    o=fixture(tmp_path);episodes=json.loads(Path(o.sentinels).read_text())
    episodes[0]['submitted_answer']=-100
    assert not sentinel_replay(episodes)[0]['Pass']
    p=tmp_path/'sentinels.json';p.write_text(json.dumps(episodes));o.sentinels=str(p)
    assert not build(o,now=NOW)['checks'][1]['Pass']
    episodes[0]['expected']='failed'
    with pytest.raises(ValueError,match='ground-truth'):sentinel_replay(episodes)


def test_pipeline_strict_half_boundary():
    previous=dict(version=1,built_at='2026-12-24T00:00:00Z',sessions=101,tools=101)
    current=dict(newest_event='2026-12-25T00:00:00Z',sessions=51,tools=51)
    assert not freshness(NOW,current,previous)
    current['sessions']=50
    assert 'more than 50%' in freshness(NOW,current,previous)


def test_sanitiser_failure_blocks_publication(tmp_path,monkeypatch):
    o=fixture(tmp_path)
    monkeypatch.setattr(Sanitizer,'text',lambda self,x:x)
    with pytest.raises(ValueError,match='sanitiser canary'):build(o,now=NOW)
    assert not Path(o.out_dir).exists()


def test_parity_checker_rejects_a_control_gap(tmp_path):
    o=fixture(tmp_path);build(o,now=NOW)
    original=Path(o.out_dir);other=tmp_path/'other';shutil.copytree(original,other)
    spec=importlib.util.spec_from_file_location('parity_checker',ROOT/'scripts/check-dashboard-parity.py')
    checker=importlib.util.module_from_spec(spec);spec.loader.exec_module(checker)
    assert checker.compare(original,other)['passed']
    page=other/'trace.html';page.write_text(page.read_text().replace('id="tab-waterfall"','id="missing-waterfall"'))
    assert not checker.compare(original,other)['passed']


def test_compiled_sanitiser_matches_reference_rules():
    from agent_eval.sanitize import sanitize_text
    san=Sanitizer(ROOT/'fixtures/sanitize_rules.json')
    probes=['ghp_'+'A'*40,'sk-'+'b'*32,'/Users/fakeuser/private','/home/fakeuser/file','fake.person@example.invalid','This is idiotic.',
            '192.168.1.1','2001:db8::1','+1 (415) 555-0123','Authorization: Bearer abcdef123456789','password=actual-secret-value','password=required',
            'Python version 3.12.16','tokenizer=default','HOST=private-host.example.internal','api_key="abc123secretvalue"']
    for probe in probes:assert san.text(probe)==sanitize_text(probe,san.rules,use_presidio=False)[0]


def test_packing_and_short_model_labels():
    xs=[0.]*150;ys=pack_swarm(xs,1.)
    assert ys==pack_swarm(xs,1.)
    assert all(abs(a-b)>=4.99 for i,a in enumerate(ys) for b in ys[:i])
    assert short_model('provider/model-20261224 · high')=='model'
    assert len(short_model('x'*40))==18
