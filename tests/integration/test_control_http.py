"""Real TCP/HTTP + actual SQLite; these are control-plane tests, not full P0."""
import hashlib, json, os, socket, sqlite3, subprocess, sys, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import httpx, pytest
from jsonschema import Draft202012Validator, FormatChecker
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

def test_reject_invalid_and_unimplemented_routes(server):
    base,_=server
    for body in ({'domain':'production'},{'domain':'fintech','secret':'bad'},{}):
        r=httpx.post(base+'/api/v1/sessions',json=body);assert r.status_code==422;validate('ErrorEnvelope',r.json())
    sid=str(uuid.uuid4());rid=str(uuid.uuid4())
    r=httpx.post(f'{base}/internal/v1/sessions/{sid}/runs/{rid}/tools/refund',json={});assert r.status_code==404;validate('ErrorEnvelope',r.json())
    r=httpx.options(base+'/api/v1/sessions',headers={'Origin':'http://localhost:3000','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type,authorization'});assert r.status_code==200;assert r.headers['access-control-allow-origin']=='http://localhost:3000'
    r=httpx.options(base+'/api/v1/sessions',headers={'Origin':'https://untrusted.example','Access-Control-Request-Method':'POST'});assert 'access-control-allow-origin' not in r.headers
