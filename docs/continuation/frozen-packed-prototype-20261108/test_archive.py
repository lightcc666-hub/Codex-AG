"""Only fresh private synthetic databases; real subprocess exits are intentional."""
import copy
import json
import os
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import zlib

import pytest
from archive import (Archive,Blocked,CONTRACT,HEADER,MAX_TOTAL,canonical,sha,
                     pack_block,unpack_block,prepare,recipe_parts,raw_check)


def scope(run='run',account='account',fence=1,operation='advance'):
    return {'owner':'self-authored-test-owner','account':account,'strategy':'strategy_'+account,'run':run,'fence':fence,'operation':operation}


def payload(seed=0,noise=False):
    return canonical({'synthetic':True,'text':random.Random(seed).randbytes(500000).hex() if noise else '自制原型测试'*1000,'seed':seed})


def result(s):return sha(canonical({'synthetic':True,'run':s['run'],'result':'fixture-only-not-financial-ledger'}))


def registered(path,s=None,seed=0,noise=False):
    a=Archive.create(path);s=s or scope();raw=payload(seed,noise)
    a.register(s,sha(raw),result(s));return a,s,raw


def start_child(path,s,*,stage='',seed=0,noise=False):
    request={'scope':s,'stage':stage,'seed':seed,'noise':noise}
    p=subprocess.Popen([sys.executable,'-B',__file__,'--child',str(path),json.dumps(request)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert p.stdout.readline().strip()=='READY'
    return p


def release(children):
    for p in children:p.stdin.write('go\n');p.stdin.flush()
    values=[]
    try:
        for p in children:
            out,err=p.communicate(timeout=90)
            values.append((p.returncode,out.strip(),err))
    finally:
        for p in children:
            if p.poll() is None:p.terminate();p.wait(timeout=10)
    return values


def test_persisted_bytes_scope_idempotence_and_immutable_rows(tmp_path):
    a,s,raw=registered(tmp_path/'archive.sqlite')
    assert a.publish(s,raw,result(s))=='CREATED'
    before=a.stats();assert a.publish(s,raw,result(s))=='EXISTING' and a.stats()==before
    assert Archive(a.path).load(s,sha(raw),result(s))==raw
    for field,new in [('owner','someone_else'),('account','elsewhere'),('strategy','another_strategy'),('run','unregistered'),('fence',2),('operation','gap')]:
        with pytest.raises(Blocked):a.load({**s,field:new},sha(raw),result(s))
        with pytest.raises(Blocked):a.publish({**s,field:new},raw,result(s))
    with pytest.raises(Blocked):a.publish(s,payload(1),result(s))
    with pytest.raises(Blocked):a.publish(s,raw,'0'*64)
    with pytest.raises(Blocked):a.register({**scope('new'),'owner':'someone_else'},sha(raw),result(s))
    with a.connection() as c:
        with pytest.raises(sqlite3.IntegrityError):c.execute('UPDATE bindings SET account=?',('elsewhere',))
    assert a.stats()==before


def test_account_namespace_and_old_fence_are_not_adopted(tmp_path):
    a,s,raw=registered(tmp_path/'archive.sqlite',scope(fence=2))
    with pytest.raises(Blocked):a.publish({**s,'fence':1},raw,result(s))
    a.publish(s,raw,result(s));other=scope('other-run','other-account')
    a.register(other,sha(raw),result(other));a.publish(other,raw,result(other))
    with a.connection() as c:
        assert c.execute('SELECT count(DISTINCT account) FROM chunks').fetchone()[0]==2
    assert a.load(other,sha(raw),result(other))==raw


@pytest.mark.parametrize('bad',['missing','changed','truncated','trailing','concatenated','oversized','codec','account','length'])
def test_bounded_block_rejects_bad_streams(bad):
    raw=b'A'*16000;key=sha(raw);meta,data=pack_block('account',raw);m=json.loads(meta)
    if bad=='missing':data=None
    elif bad=='changed':data=b'wrong-stream'
    elif bad=='truncated':data=data[:-1]
    elif bad=='trailing':data+=b'garbage'
    elif bad=='concatenated':data+=zlib.compress(b'more')
    elif bad=='oversized':data=zlib.compress(b'A'*100000)
    elif bad=='codec':m['codec']='unknown'
    elif bad=='account':m['account']='another-account'
    elif bad=='length':m['raw_bytes']+=1
    if isinstance(data,bytes):m['stored_bytes']=len(data)
    with pytest.raises(Blocked):unpack_block('account',key,canonical(m),data)


def test_binary_recipe_and_raw_expansion_limits():
    recipe,_=prepare('account',payload())
    for bad in [recipe+b'x',recipe[:-1],b'WRONG!'+recipe[6:],HEADER.pack(b'AGPP1\0',2*1024*1024+1,b'x'*32,1)+b'x'*36]:
        with pytest.raises(Blocked):recipe_parts(bad)
    for bad in [b' '* (2*1024*1024+1),b'['*10000+b'0'+b']'*10000,canonical([0]*100001)]:
        with pytest.raises(Blocked):raw_check(bad)


@pytest.mark.parametrize('fault',['missing_block','changed_block','wrong_recipe'])
def test_injected_persistent_references_rollback_before_commit(tmp_path,monkeypatch,fault):
    import archive as module
    a,s,raw=registered(tmp_path/'archive.sqlite');before=a.stats();original=module.prepare
    def injected(account,value):
        recipe,blocks=original(account,value);key=next(iter(blocks))
        if fault=='missing_block':blocks={k:v for k,v in blocks.items() if k!=key}
        elif fault=='changed_block':
            meta,packed=blocks[key];blocks[key]=(meta,bytes([packed[0]^1])+packed[1:])
        else:recipe=b'WRONG!'+recipe[6:]
        return recipe,blocks
    monkeypatch.setattr(module,'prepare',injected)
    with pytest.raises(Blocked):a.publish(s,raw,result(s))
    assert Archive(a.path).stats()==before
    with a.connection() as c:
        assert c.execute('SELECT count(*) FROM tasks').fetchone()[0]==1
        for table in ['chunks','recipes','bindings','receipts']:
            assert c.execute('SELECT count(*) FROM '+table).fetchone()[0]==0


@pytest.mark.parametrize('stage',['blocks','binding','receipt','before_commit','after_commit'])
def test_real_process_exit_and_lost_response(tmp_path,stage):
    a,s,raw=registered(tmp_path/'archive.sqlite');before=a.stats()
    code,out,err=release([start_child(a.path,s,stage=stage)])[0]
    assert code==71 and not out,(code,out,err)
    reopened=Archive(a.path)
    if stage=='after_commit':
        assert reopened.stats()['bindings']==reopened.stats()['receipts']==1
        assert reopened.load(s,sha(raw),result(s))==raw
        assert reopened.publish(s,raw,result(s))=='EXISTING'
    else:
        assert reopened.stats()==before
        with pytest.raises(Blocked):reopened.load(s,sha(raw),result(s))
        assert reopened.publish(s,raw,result(s))=='CREATED'
    assert reopened.stats()['bindings']==reopened.stats()['receipts']==1


def test_two_process_same_request_exactly_one_receipt(tmp_path):
    a,s,raw=registered(tmp_path/'archive.sqlite')
    values=release([start_child(a.path,s),start_child(a.path,s)])
    assert sorted(x[1] for x in values)==['CREATED','EXISTING'] and all(x[0]==0 for x in values),values
    assert a.stats()['bindings']==a.stats()['receipts']==1 and a.load(s,sha(raw),result(s))==raw


def test_two_process_last_binding_slot(tmp_path):
    a=Archive.create(tmp_path/'archive.sqlite');raw=payload()
    for n in range(65):
        s=scope('run'+str(n));a.register(s,sha(raw),result(s))
        if n<63:a.publish(s,raw,result(s))
    values=release([start_child(a.path,scope('run63')),start_child(a.path,scope('run64'))])
    assert sorted(x[1] for x in values)==['BLOCKED:binding budget','CREATED'],values
    assert a.stats()['bindings']==a.stats()['receipts']==64


def test_two_process_real_sixteen_mib_boundary(tmp_path):
    a=Archive.create(tmp_path/'archive.sqlite');maximum=0;n=0
    while True:
        s=scope('noise'+str(n));raw=payload(n,True);before=a.stats()['logical_bytes']
        a.register(s,sha(raw),result(s));a.publish(s,raw,result(s));after=a.stats()['logical_bytes']
        maximum=max(maximum,after-before);n+=1;remaining=MAX_TOTAL-after
        if remaining<2*maximum-8192:
            assert remaining>maximum+8192,(n,remaining,maximum)
            break
        assert n<60
    contenders=[scope('noise'+str(i)) for i in [n,n+1]]
    for i,s in zip([n,n+1],contenders):a.register(s,sha(payload(i,True)),result(s))
    values=release([start_child(a.path,s,seed=i,noise=True) for i,s in zip([n,n+1],contenders)])
    assert sorted(x[1] for x in values)==['BLOCKED:stored byte budget','CREATED'],values
    stats=a.stats();assert stats['logical_bytes']<=MAX_TOTAL and stats['bindings']==stats['receipts']==n+1
    print(json.dumps({'byte_race_prefill':n,'actual_quota':MAX_TOTAL,'final':stats}))


if __name__=='__main__' and len(sys.argv)>1 and sys.argv[1]=='--child':
    path=Path(sys.argv[2]);request=json.loads(sys.argv[3]);s=request['scope']
    print('READY',flush=True);sys.stdin.readline()
    def checkpoint(stage):
        if stage==request['stage']:os._exit(71)
    try:print(Archive(path).publish(s,payload(request['seed'],request['noise']),result(s),checkpoint),flush=True)
    except Blocked as exc:print('BLOCKED:'+str(exc),flush=True)
