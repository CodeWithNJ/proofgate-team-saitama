"""Runnable Phase 0 control plane; no fake run/tool results."""
import hashlib, hmac, os, secrets, sqlite3, uuid
from contextlib import asynccontextmanager, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

ROOT=Path(__file__).resolve().parents[2]
DOMAIN=Literal['fintech','hospital','crm']
class SessionCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    domain: DOMAIN
class Session(BaseModel):
    session_id: uuid.UUID
    domain: DOMAIN
    created_at: datetime
    expires_at: datetime
class SessionCreated(Session):
    session_token: str
class ApiError(Exception):
    def __init__(self,status,code,message): self.status,self.code,self.message=status,code,message

def connect(app):
    c=sqlite3.connect(app.state.control_path,timeout=5)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c

@asynccontextmanager
async def lifespan(app):
    data=Path(os.environ.get('PROOFGATE_DATA_DIR','.data')).resolve();data.mkdir(parents=True,exist_ok=True)
    app.state.control_path=data/'control.sqlite'
    with closing(connect(app)) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript((ROOT/'contracts/control.sql').read_text())
    yield

app=FastAPI(title='ProofGate — Phase 0 baseline',version='0.1.0',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(CORSMiddleware,allow_origins=[os.getenv('PROOFGATE_ALLOWED_ORIGIN','http://localhost:3000')],allow_methods=['GET','POST'],allow_headers=['Authorization','Content-Type','Last-Event-ID'],allow_credentials=False)
@app.middleware('http')
async def no_store(request,call_next):
    response=await call_next(request);response.headers['Cache-Control']='no-store';return response

def error(status,code,message):
    return JSONResponse(status_code=status,content={'error':{'code':code,'message':message,'request_id':str(uuid.uuid4())}})
@app.exception_handler(ApiError)
async def api_error(request,exc):return error(exc.status,exc.code,exc.message)
@app.exception_handler(RequestValidationError)
async def invalid(request,exc):return error(422,'INVALID_REQUEST','Request does not match schema')
@app.exception_handler(StarletteHTTPException)
async def http_error(request,exc):return error(exc.status_code,'HTTP_ERROR','Request could not be served')
@app.exception_handler(sqlite3.Error)
async def db_error(request,exc):return error(503,'STORAGE_UNAVAILABLE','Storage unavailable')
@app.get('/health')
def health(): return {'status':'ok','contract_version':'0.1.0'}

def digest(token):return hashlib.sha256(token.encode()).hexdigest()
@app.post('/api/v1/sessions',status_code=201,response_model=SessionCreated)
def create_session(body:SessionCreate):
    # Domain IDs are accepted for future pods; does not imply domain run support.
    now=datetime.now(timezone.utc); expiry=now+timedelta(seconds=int(os.getenv('PROOFGATE_SESSION_TTL_SECONDS','3600')))
    sid=str(uuid.uuid4());token=secrets.token_urlsafe(32)
    with closing(connect(app)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT COUNT(*) FROM sessions WHERE expires_at>?',(now.isoformat(),)).fetchone()[0]>=int(os.getenv('PROOFGATE_MAX_SESSIONS','100')):
            raise ApiError(429,'SESSION_LIMIT','Active session limit reached')
        c.execute('INSERT INTO sessions VALUES (?,?,?,?,?)',(sid,digest(token),body.domain,now.isoformat(),expiry.isoformat()))
    return SessionCreated(session_id=sid,domain=body.domain,created_at=now,expires_at=expiry,session_token=token)
@app.get('/api/v1/sessions/{session_id}',response_model=Session)
def get_session(session_id:uuid.UUID,authorization:str|None=Header(default=None)):
    if not authorization or not authorization.startswith('Bearer '):raise ApiError(401,'UNAUTHORIZED','Invalid session credentials')
    with closing(connect(app)) as c:
        r=c.execute('SELECT * FROM sessions WHERE id=?',(str(session_id),)).fetchone()
    if r is None or not hmac.compare_digest(r['token_hash'],digest(authorization[7:])) or datetime.fromisoformat(r['expires_at'])<=datetime.now(timezone.utc):
        raise ApiError(401,'UNAUTHORIZED','Invalid session credentials')
    return Session(session_id=r['id'],domain=r['domain'],created_at=r['created_at'],expires_at=r['expires_at'])
