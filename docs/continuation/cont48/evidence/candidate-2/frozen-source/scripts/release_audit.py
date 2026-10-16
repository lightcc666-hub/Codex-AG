"""Read-only task/cost audit across retained release generations, without secrets."""
from __future__ import annotations
import hashlib,json,sqlite3
from datetime import datetime,timezone
from pathlib import Path
from apps.api.release_runtime import operation_lock,read_json,safe_directory,runtime_config_sha256

FIELDS={
    'jobs':('id','kind','status','created_at','updated_at','attempt','fence','worker','lease_until','cancel_requested'),
    'job_events':('seq','job_id','at','event'),
    'budgets':('category','limit_cents','spent_cents','reserved_cents'),
    'budget_reservations':('id','category','estimate_cents','actual_cents','status','created_at'),
    'training_reservations':('job_id','status'),
    'training_attempts':('job_id','attempt','status'),
    'runtime_controls':('id','stopped','updated_at'),
    'audit_events':('id','at','actor','action','resource'),
}


def audit_generations(install_root):
    root=safe_directory(install_root)
    with operation_lock(root):
        active=read_json(root/'activation.json');generations=[]
        for var in sorted((root/'generations').iterdir()):
            safe_directory(var)
            if not var.is_dir() or not (var/'business.sqlite').is_file():continue
            tables={};path=var/'business.sqlite'
            safe_directory(path)
            with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
                conn.row_factory=sqlite3.Row;conn.execute('BEGIN')
                existing={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for name,fields in FIELDS.items():
                    if name not in existing:
                        tables[name]={'status':'MISSING','rows':None};continue
                    columns={r[1] for r in conn.execute('PRAGMA table_info('+name+')')}
                    selected=[field for field in fields if field in columns]
                    count=conn.execute('SELECT COUNT(*) FROM '+name).fetchone()[0]
                    if count>10000:
                        tables[name]={'status':'TOO_LARGE_USE_RETAINED_DATABASE','rows':None,'count':count};continue
                    rows=[dict(row) for row in conn.execute('SELECT '+','.join(selected)+' FROM '+name+' ORDER BY '+selected[0])]
                    tables[name]={'status':'CAPTURED','rows':rows,'count':count}
                conn.rollback()
            generations.append({'runtime_generation':var.name,'active':var.name==active['runtime_generation'],
                                'configuration_sha256':runtime_config_sha256(var),'facts':tables,
                                'sensitive_payloads_exported':False})
        return {'observed_at':datetime.now(timezone.utc).isoformat(),'activation':active,'generations':generations,
                'currency':'CNY','money_unit':'INTEGER_CENTS','unknown_actual_cost':'NULL_NOT_ZERO',
                'consistency':'single-read-transaction-per-business-database; active runtime can change between generations',
                'retained_branches_automatically_merged':False,'live_enabled':False}
