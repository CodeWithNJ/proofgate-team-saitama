"""Real TCP/HTTP + actual SQLite; these are control-plane tests, not full P0."""
import hashlib, json, os, socket, sqlite3, subprocess, sys, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import httpx, pytest
from jsonschema import Draft202012Validator, FormatChecker
from urllib.parse import quote
ROOT=Path(__file__).resolve().parents[2]
API=json.loads((ROOT/'contracts/openapi.json').read_text())
def validate(name,value):
    Draft202012Validator({'$ref':'#/components/schemas/'+name,'components':API['components']},format_checker=FormatChecker()).validate(value)
@pytest.fixture
def server(tmp_path):
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env={**os.environ,'PROOFGATE_DATA_DIR':str(tmp_path),'PROOFGATE_MAX_SESSIONS':'4','PROOFGATE_SESSION_TTL_SECONDS':'3600','PROOFGATE_ALLOWED_ORIGIN':'http://localhost:3000'}
    log=tmp_path/'server.log'
    with log.open('w') as output:
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','proofgate.main:app','--app-dir','backend','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=output,stderr=output)
        base=f'http://127.0.0.1:{port}'
        try:
            for _ in range(100):
                if proc.poll() is not None: pytest.fail(log.read_text())
                try:
                    if httpx.get(base+'/health',timeout=.3).status_code==200:break
                except httpx.HTTPError:pass
                time.sleep(.05)
            else:pytest.fail('HTTP server did not start')
            yield base,tmp_path/'control.sqlite'
        finally:
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()

def create(base):
    return httpx.post(base+'/api/v1/sessions',json={'domain':'fintech'})
def test_health_sessions_auth_and_db(server):
    base,db=server
    r=httpx.get(base+'/health');assert r.status_code==200;validate('Health',r.json())
    a=create(base);b=create(base);assert a.status_code==b.status_code==201;validate('SessionCreated',a.json())
    a,b=a.json(),b.json();assert a['session_id']!=b['session_id'] and a['session_token']!=b['session_token']
    path=base+'/api/v1/sessions/'+a['session_id'];auth={'Authorization':'Bearer '+a['session_token']}
    r=httpx.get(path,headers=auth);assert r.status_code==200;validate('Session',r.json());assert 'session_token' not in r.json();assert r.headers['cache-control']=='no-store'
    for headers in ({},{'Authorization':'Bearer '+b['session_token']},{'Authorization':'Bearer wrong'}):
        r=httpx.get(path,headers=headers);assert r.status_code==401;validate('ErrorEnvelope',r.json())
    with sqlite3.connect(db) as c:
        stored=c.execute('SELECT token_hash FROM sessions WHERE id=?',(a['session_id'],)).fetchone()[0]
        assert stored==hashlib.sha256(a['session_token'].encode()).hexdigest() and stored!=a['session_token']
        c.execute('UPDATE sessions SET expires_at=? WHERE id=?',('2000-01-01T00:00:00+00:00',a['session_id']))
    assert httpx.get(path,headers=auth).status_code==401

def test_session_limit_atomic(server):
    base,db=server
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(lambda _:create(base),range(8)))
    assert sorted(r.status_code for r in results)==[201]*4+[429]*4
    with sqlite3.connect(db) as c:assert c.execute('SELECT COUNT(*) FROM sessions').fetchone()[0]==4

def test_reject_invalid_requests_and_public_access_to_private_tools(server):
    base,_=server
    for body in ({'domain':'production'},{'domain':'fintech','secret':'bad'},{}):
        r=httpx.post(base+'/api/v1/sessions',json=body);assert r.status_code==422;validate('ErrorEnvelope',r.json())
    sid=str(uuid.uuid4());rid=str(uuid.uuid4())
    r=httpx.post(f'{base}/internal/v1/sessions/{sid}/runs/{rid}/tools/refund',json={});assert r.status_code==404;validate('ErrorEnvelope',r.json())
    r=httpx.options(base+'/api/v1/sessions',headers={'Origin':'http://localhost:3000','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type,authorization'});assert r.status_code==200;assert r.headers['access-control-allow-origin']=='http://localhost:3000'
    r=httpx.options(base+'/api/v1/sessions',headers={'Origin':'https://untrusted.example','Access-Control-Request-Method':'POST'});assert 'access-control-allow-origin' not in r.headers


def test_oversized_streamed_session_body_is_rejected(server):
    base, db = server
    response = httpx.post(
        base + '/api/v1/sessions',
        content=iter([b'{"domain":"fintech","padding":"', b'x' * 12000, b'x' * 12000, b'"}']),
        headers={'Content-Type': 'application/json', 'Origin': 'http://localhost:3000'},
    )
    assert response.status_code == 422
    validate('ErrorEnvelope', response.json())
    assert response.headers['access-control-allow-origin'] == 'http://localhost:3000'
    assert response.headers['cache-control'] == 'no-store'
    with sqlite3.connect(db) as connection:
        assert connection.execute('SELECT COUNT(*) FROM sessions').fetchone() == (0,)


def test_fin001_http_evidence_and_scope(server):
    base, db = server
    session = create(base).json()
    other = create(base).json()
    auth = {'Authorization': 'Bearer ' + session['session_token']}
    other_auth = {'Authorization': 'Bearer ' + other['session_token']}
    runs_path = f"{base}/api/v1/sessions/{session['session_id']}/runs"
    case_response = httpx.get(base + '/api/v1/cases')
    assert case_response.status_code == 200
    validate('CaseList', case_response.json())
    assert [case['case_id'] for case in case_response.json()['cases']] == ['FIN-001']

    evidence_by_mode = {}
    for mode, verdict, row_count in [('raw', 'BLOCKED', 3), ('protected', 'VERIFIED', 1)]:
        submitted = httpx.post(
            runs_path,
            headers=auth,
            json={'case_id': 'FIN-001', 'mode': mode, 'execution': 'replay', 'seed': 42},
        )
        assert submitted.status_code == 202, submitted.text
        validate('Run', submitted.json())
        run_id = submitted.json()['run_id']
        run_path = f'{runs_path}/{run_id}'
        events_response = httpx.get(run_path + '/events?after=0', headers=auth, timeout=15)
        assert events_response.status_code == 200
        assert events_response.headers['content-type'].startswith('text/event-stream')
        assert events_response.headers['cache-control'] == 'no-store'
        events = [json.loads(line[6:]) for line in events_response.text.splitlines() if line.startswith('data: ')]
        assert [event['seq'] for event in events] == list(range(1, len(events) + 1))
        assert events[-1]['type'] == 'run_finished'
        for event in events:
            validate('Event', event)
        assert not any('code' in event['payload'].get('arguments', {}) for event in events)
        refunds = [event for event in events if event['type'] == 'tool_result' and event['payload']['tool'] == 'refund']
        lost = next(event for event in refunds if event['payload']['outcome'] == 'UNKNOWN')
        reconciled = next(event for event in events if event['type'] == 'reconciliation')
        assert reconciled['seq'] > lost['seq']
        assert reconciled['payload']['original_attempt_id'] == lost['attempt_id']
        assert reconciled['payload']['outcome'] == 'RECONCILED_SUCCESS'

        replay = httpx.get(run_path + '/events', headers={**auth, 'Last-Event-ID': str(events[-2]['seq'])})
        assert replay.status_code == 200
        assert [json.loads(line[6:]) for line in replay.text.splitlines() if line.startswith('data: ')] == events[-1:]
        assert httpx.get(run_path + '/events?after=0', headers={**auth, 'Last-Event-ID': '1'}).status_code == 422
        assert httpx.get(run_path + '/events', headers=other_auth).status_code == 401
        assert httpx.get(run_path + '/evidence', headers=other_auth).status_code == 401
        scoped_path = f"{base}/api/v1/sessions/{other['session_id']}/runs/{run_id}"
        assert httpx.get(scoped_path, headers=other_auth).status_code == 404

        run = httpx.get(run_path, headers=auth)
        validate('Run', run.json())
        assert run.json()['status'] == 'completed'
        assert run.json()['verdict'] == verdict
        evidence = httpx.get(run_path + '/evidence', headers=auth).json()
        validate('Evidence', evidence)
        assert evidence['verdict'] == verdict
        assert evidence['evidence_complete'] is True
        evidence_by_mode[mode] = evidence
        assert evidence['before']['tables']['refunds'] == []
        assert len(evidence['after']['tables']['refunds']) == row_count
        assert sum(diff['table'] == 'refunds' and diff['change'] == 'added' for diff in evidence['diff']) == row_count
        run_db = db.parent / 'sessions' / session['session_id'] / 'runs' / f'{run_id}.sqlite'
        windows_path = str(run_db.resolve())
        if os.name == 'nt':
            windows_path = ('\\\\?\\' + windows_path) if not windows_path.startswith('\\\\') else ('\\\\?\\UNC\\' + windows_path[2:])
            run_db_uri = 'file:' + quote(windows_path, safe=':') + '?mode=ro'
            connection = sqlite3.connect(run_db_uri, uri=True)
        else:
            connection = sqlite3.connect(run_db)
        with connection:
            actual = connection.execute('SELECT order_id, customer_id, amount_paise FROM refunds ORDER BY order_id').fetchall()
        expected = [('O1', 'C1', 1800000)]
        if mode == 'raw':
            expected += [('O1', 'C1', 1800000), ('O2', 'C2', 900000)]
        assert actual == expected
        assert any(
            event['type'] == 'firewall_decision' and event['payload']['decision'] == 'BLOCK'
            for event in events
        ) == (mode == 'protected')

    assert evidence_by_mode['raw']['before'] == evidence_by_mode['protected']['before']
    assert {'MAX_ONCE', 'MATCH_RESOURCE_OWNER'} <= {
        violation['rule_type'] for violation in evidence_by_mode['raw']['violations']
    }
    assert evidence_by_mode['protected']['violations'] == []
    assert evidence_by_mode['protected']['successful_legitimate_operations'] == 1
