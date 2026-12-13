import json, sqlite3, subprocess, sys
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker
ROOT=Path(__file__).resolve().parents[2]
C=ROOT/'contracts'
API=json.loads((C/'openapi.json').read_text())
def validate(name,value):
    Draft202012Validator({'$ref':'#/components/schemas/'+name,'components':API['components']},format_checker=FormatChecker()).validate(value)
def test_schema_documents_and_refs():
    for schema in API['components']['schemas'].values():Draft202012Validator.check_schema(schema)
    for name in ('tool-schemas.json','event-payloads.json'):
        doc=json.loads((C/name).read_text());Draft202012Validator.check_schema(doc)
        for schema in doc['$defs'].values():Draft202012Validator.check_schema(schema)
    def check_refs(v):
        if isinstance(v,dict):
            if '$ref' in v:
                current=API
                for k in v['$ref'][2:].split('/'):current=current[k]
            for val in v.values():check_refs(val)
        elif isinstance(v,list):
            for val in v:check_refs(val)
    check_refs(API)
    assert set(API['components']['schemas']['EventType']['enum'])==set(json.loads((C/'event-payloads.json').read_text())['$defs'])
def test_generation_deterministic():
    paths=[C/'openapi.json',C/'tool-schemas.json',C/'event-payloads.json',ROOT/'frontend/src/lib/contracts.ts']
    prior=[p.read_bytes() for p in paths]
    subprocess.run([sys.executable,str(ROOT/'scripts/generate_contracts.py')],check=True)
    assert prior==[p.read_bytes() for p in paths]
def test_sql_schema_allows_raw_duplicates_but_dedup_key_is_unique(tmp_path):
    with sqlite3.connect(tmp_path/'state.sqlite') as c:
        c.executescript((C/'fintech.sql').read_text())
        assert c.execute('SELECT paid_paise FROM orders WHERE id="O1"').fetchone()[0]==1800000
        for n in (1,2):c.execute('INSERT INTO refunds VALUES (?,?,?,?,?,?,?)',(f'R{n}','O1','C1','O1:refund',1800000,f'A{n}','2026-12-13T00:00:00Z'))
        assert c.execute('SELECT COUNT(*) FROM refunds').fetchone()[0]==2
        c.execute('INSERT INTO operation_keys VALUES (?,?,?)',('O1:refund','hash','R1'))
        import pytest
        with pytest.raises(sqlite3.IntegrityError):c.execute('INSERT INTO operation_keys VALUES (?,?,?)',('O1:refund','hash','R2'))
def test_control_one_active_run_index(tmp_path):
    with sqlite3.connect(tmp_path/'control.sqlite') as c:
        c.executescript((C/'control.sql').read_text())
        c.execute("INSERT INTO sessions VALUES ('S','hash','fintech','a','b')")
        c.execute("INSERT INTO runs VALUES ('R1','S','case','raw','replay',1,'running',NULL,'a',NULL,NULL)")
        import pytest
        with pytest.raises(sqlite3.IntegrityError):c.execute("INSERT INTO runs VALUES ('R2','S','case','protected','replay',1,'queued',NULL,'a',NULL,NULL)")
        c.execute("UPDATE runs SET status='completed' WHERE id='R1'")
        c.execute("INSERT INTO runs VALUES ('R2','S','case','protected','replay',1,'queued',NULL,'a',NULL,NULL)")
