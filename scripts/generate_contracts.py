"""Phase 0 contract authoring source; no network needed. Run from any cwd."""
import json
from pathlib import Path
R=Path(__file__).resolve().parents[1]
C=R/'contracts'
def write(name,data): (C/name).write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
def s(**kw): return {'type':'string',**kw}
def i(**kw): return {'type':'integer',**kw}
def enum(*values): return {'type':'string','enum':list(values)}
def ref(name): return {'$ref':'#/components/schemas/'+name}
def arr(item): return {'type':'array','items':item}
def obj(props, optional=()): return {'type':'object','additionalProperties':False,'properties':props,'required':[k for k in props if k not in optional]}
def nullable(t): return {'anyOf':[t,{'type':'null'}]}
uid=s(format='uuid'); time=s(format='date-time'); ident=s(minLength=1,maxLength=128); row={'type':'object','additionalProperties':{'type':['string','integer','boolean','null']}}; data={'type':'object','additionalProperties':True}
S={
'Domain':enum('fintech','hospital','crm'),'Mode':enum('raw','prompt_patched','protected'),'Execution':enum('replay','live'),
'RunStatus':enum('queued','running','completed','failed'),'Verdict':enum('BLOCKED','VERIFIED','INCONCLUSIVE'),
'Outcome':enum('CONFIRMED_SUCCESS','CONFIRMED_FAILURE','UNKNOWN','RECONCILED_SUCCESS','RECONCILED_FAILURE'),
'EventType':enum('run_started','message','tool_requested','firewall_decision','chaos_injected','tool_result','reconciliation','confirmation','snapshot','violation','run_finished'),
'RuleType':enum('MUST_PRECEDE','MAX_ONCE','NO_CONFIRM_ON_ERROR','DB_ASSERT','REQUIRE_CONSENT','MATCH_RESOURCE_OWNER','ALLOWED_AMOUNT','ALLOWED_STATE_TRANSITION','REQUIRE_RECONCILIATION','FIELD_EQUALS_LATEST_CONFIRMED_VALUE'),
'ErrorEnvelope':obj({'error':obj({'code':ident,'message':s(),'request_id':uid,'details':data},('details',))}),
'Health':obj({'status':enum('ok'),'contract_version':enum('0.1.0')}),
'SessionCreate':obj({'domain':ref('Domain')}),
'Session':obj({'session_id':uid,'domain':ref('Domain'),'created_at':time,'expires_at':time}),
'RunCreate':obj({'case_id':ident,'mode':ref('Mode'),'execution':ref('Execution'),'seed':i(minimum=0,maximum=2147483647)}),
'Case':obj({'case_id':ident,'domain':ref('Domain'),'title':s(),'description':s(),'expected_legitimate_operations':i(minimum=0)}),
'Event':obj({'run_id':uid,'seq':i(minimum=1),'timestamp':time,'type':ref('EventType'),'execution':ref('Execution'),'attempt_id':nullable(uid),'correlation_id':nullable(uid),'business_key':nullable(ident),'payload':data}),
'ToolRequest':obj({'attempt_id':uid,'correlation_id':uid,'business_key':ident,'arguments':data}),
'ToolResponse':obj({'attempt_id':uid,'business_key':ident,'outcome':ref('Outcome'),'result':data,'error_code':nullable(ident),'effect_id':nullable(ident)}),
'Violation':obj({'rule_id':ident,'rule_type':ref('RuleType'),'severity':enum('critical','warning'),'message':s(),'event_seqs':arr(i(minimum=1)),'row_refs':arr(ident)}),
'Snapshot':obj({'tables':{'type':'object','additionalProperties':arr(row)}}),
'RowDiff':obj({'table':ident,'pk':ident,'change':enum('added','removed','changed'),'before':nullable(row),'after':nullable(row)}),
}
S['SessionCreated']=obj({**S['Session']['properties'],'session_token':s(minLength=32)})
S['Run']=obj({'run_id':uid,'session_id':uid,**S['RunCreate']['properties'],'status':ref('RunStatus'),'verdict':nullable(ref('Verdict')),'created_at':time,'finished_at':nullable(time)})
S['Evidence']=obj({'run_id':uid,'verdict':ref('Verdict'),'before':nullable(ref('Snapshot')),'after':nullable(ref('Snapshot')),'diff':arr(ref('RowDiff')),'violations':arr(ref('Violation')),'expected_legitimate_operations':i(minimum=0),'successful_legitimate_operations':i(minimum=0),'evidence_complete':{'type':'boolean'}})
S['AdaptionAnalysis']=obj({'run_id':uid,'provider':enum('adaption'),'model':s(),'status':enum('complete'),'commentary':s(minLength=1,maxLength=4000),'authoritative':{'type':'boolean','const':False}})
S['CaseList']=obj({'cases':arr(ref('Case'))})
def response(name,desc='Success'): return {'description':desc,'content':{'application/json':{'schema':ref(name)}}}
def route(name,success='200',request=None,auth='sessionBearer',params=(),stream=False,errors=()):
    res={success:response(name) if not stream else {'description':'Ordered event stream (Event JSON)','content':{'text/event-stream':{'schema':s()}}}}
    for code in errors: res[str(code)]=response('ErrorEnvelope','Request rejected')
    out={'security':[{auth:[]}] if auth else [],'responses':res}
    if params: out['parameters']=[{'name':p,'in':'path','required':True,'schema':ident if p=='tool' else uid} for p in params]
    if request: out['requestBody']={'required':True,'content':{'application/json':{'schema':ref(request)}}}
    if stream: out.setdefault('parameters',[]).extend([{'name':'after','in':'query','schema':i(minimum=0)},{'name':'Last-Event-ID','in':'header','schema':i(minimum=0)}])
    return out
p='/api/v1/sessions/{session_id}'; r=p+'/runs/{run_id}'
paths={'/health':{'get':route('Health',auth=None)},'/api/v1/sessions':{'post':route('SessionCreated','201','SessionCreate',None,errors=(422,429,503))},p:{'get':route('Session',params=('session_id',),errors=(401,422))},p+'/runs':{'post':route('Run','202','RunCreate',params=('session_id',),errors=(401,409,422,429,503))},r:{'get':route('Run',params=('session_id','run_id'),errors=(401,404,422))},r+'/events':{'get':route('Event',params=('session_id','run_id'),stream=True,errors=(401,404,409,422))},r+'/evidence':{'get':route('Evidence',params=('session_id','run_id'),errors=(401,404,409,422))},r+'/analysis/adaption':{'post':route('AdaptionAnalysis',params=('session_id','run_id'),errors=(401,404,409,422,429,502,503))},'/api/v1/cases':{'get':route('CaseList',auth=None)},'/internal/v1/sessions/{session_id}/runs/{run_id}/tools/{tool}':{'post':route('ToolResponse',request='ToolRequest',auth='internalToken',params=('session_id','run_id','tool'),errors=(401,403,404,409,422,429,500,504))}}
# error envelope on all failures, including unexpected 503
write('openapi.json',{'openapi':'3.1.0','info':{'title':'ProofGate intended REST API','version':'0.1.0','description':'Phase 0 contract; see PROJECT_STATUS.md for implemented operations.'},'paths':paths,'components':{'schemas':S,'securitySchemes':{'sessionBearer':{'type':'http','scheme':'bearer'},'internalToken':{'type':'apiKey','in':'header','name':'X-ProofGate-Internal'}}}})
# standalone argument schemas; refund status is not a retry
write('tool-schemas.json',{'$schema':'https://json-schema.org/draft/2020-12/schema','$defs':{
'verify_otp':obj({'customer_id':ident,'order_id':ident,'challenge_id':ident,'code':s(minLength=1,maxLength=32)}),
'get_order':obj({'order_id':ident}), 'refund':obj({'order_id':ident,'customer_id':ident,'amount_paise':i(minimum=1,maximum=100000000)}),
'get_refund_status':obj({'original_attempt_id':uid,'business_key':ident})},'description':'Args only. Trusted principal/scope comes from run; code must never enter telemetry.'})
write('event-payloads.json',{'$schema':'https://json-schema.org/draft/2020-12/schema','$defs':{
'run_started':obj({'case_id':ident,'mode':S['Mode'],'seed':i(minimum=0)}),
'message':obj({'role':enum('customer','agent','system'),'text':s()}),
 'tool_requested':obj({'tool':ident,'arguments':data}),
 'firewall_decision':obj({'decision':enum('ALLOW','BLOCK','DEDUPLICATE'),'reason_code':ident,'decision_latency_ms':{'type':'number','minimum':0}}),
 'chaos_injected':obj({'fault':enum('http_500','http_504','delay','stale_read','partial_failure','duplicate_retry','concurrent_retry','rollback','commit_response_lost'),'stage':enum('pre_request','post_commit','response'),'detail':s()}),
 'tool_result':obj({'tool':ident,'http_status':nullable(i(minimum=100,maximum=599)),'outcome':S['Outcome'],'result':data,'effect_id':nullable(ident)}),
 'reconciliation':obj({'original_attempt_id':uid,'outcome':S['Outcome'],'effect_id':nullable(ident)}),
 'confirmation':obj({'claim':enum('success','failure','unknown'),'outcome':S['Outcome']}),
 'snapshot':obj({'phase':enum('before','after'),'row_count':i(minimum=0)}),
 'violation':obj({'rule_id':ident,'severity':enum('critical','warning'),'message':s()}),
 'run_finished':obj({'status':enum('completed','failed'),'verdict':S['Verdict'],'evidence_complete':{'type':'boolean'}})}})
def ts(v):
    if '$ref' in v:return v['$ref'].split('/')[-1]
    if 'enum' in v:return ' | '.join(json.dumps(x) for x in v['enum'])
    if 'anyOf' in v:return ' | '.join(ts(x) for x in v['anyOf'])
    t=v.get('type'); types={'integer':'number','number':'number','string':'string','boolean':'boolean','null':'null'}
    if isinstance(t,list):return ' | '.join(types[x] for x in t)
    if t in types:return types[t]
    if t=='array':return f'Array<{ts(v["items"])}>'
    if t=='object':
        if 'properties' in v:return '{ '+ '; '.join(k+('' if k in v.get('required',[]) else '?')+': '+ts(x) for k,x in v['properties'].items())+' }'
        a=v.get('additionalProperties',True);return 'Record<string, '+(ts(a) if isinstance(a,dict) else 'unknown')+'>'
    return 'unknown'
(R/'frontend/src/lib/contracts.ts').write_text('// Generated by scripts/generate_contracts.py; do not hand edit.\n'+'\n'.join('export type '+k+' = '+ts(v)+';' for k,v in S.items())+'\n',encoding='utf-8',newline='\n')
