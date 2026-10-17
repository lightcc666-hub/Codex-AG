"""Transactional compare-and-update versions for mutable research configuration."""
import re
from fastapi import HTTPException

def current_version(conn, scope):
    conn.execute('CREATE TABLE IF NOT EXISTS object_versions(scope TEXT PRIMARY KEY,version INTEGER NOT NULL CHECK(version>=0))')
    row=conn.execute('SELECT version FROM object_versions WHERE scope=?',(scope,)).fetchone()
    return row[0] if row else 0

def require_version(conn, scope, request, expected, latest, proposed, resource_type, allow_initial=False):
    current=current_version(conn,scope)
    header=request.headers.get('if-match')
    if header is not None:
        match=re.fullmatch(r'"?(0|[1-9][0-9]{0,15})"?',header)
        if not match or header.startswith('"')!=header.endswith('"'):
            raise HTTPException(400,{'code':'INVALID_VERSION','message':'If-Match必须为单个非负整数版本'})
        supplied=int(match.group(1))
        if expected is not None and expected!=supplied:
            raise HTTPException(400,{'code':'INVALID_VERSION','message':'请求体版本与If-Match不一致'})
        expected=supplied
    # Initial creation/default version0 is safe for legacy callers: only one can
    # create; subsequent missing-version requests cannot overwrite that result.
    if expected is None and current==0 and allow_initial:expected=0
    if expected!=current:
        fields=[{'field':k,'latest_value':v} for k,v in latest.items() if k in proposed and proposed[k]!=v and isinstance(v,(str,int,float,bool,type(None)))]
        if not fields:fields=[{'field':k,'latest_value':v} for k,v in latest.items() if isinstance(v,(str,int,float,bool,type(None)))]
        raise HTTPException(409,{'code':'VERSION_CONFLICT','message':'对象已被其他请求修改；请核对最新值后明确重新提交，不能自动覆盖',
                                'conflict':{'resource_type':resource_type,'current_version':current,'submitted_version':expected,'fields':fields}})
    return current

def advance_version(conn,scope,current):
    conn.execute('INSERT INTO object_versions(scope,version) VALUES(?,?) ON CONFLICT(scope) DO UPDATE SET version=excluded.version',(scope,current+1))
    return current+1
