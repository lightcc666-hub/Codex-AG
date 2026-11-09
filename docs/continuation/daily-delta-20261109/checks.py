"""Self-authored small data; no source/network/production admission authority."""
from pathlib import Path
import copy,json,sqlite3,sys,threading,subprocess,os,zlib
from concurrent.futures import ThreadPoolExecutor
sys.path[:0]=[str(Path(__file__).resolve().parents[3]),str(Path(__file__).resolve().parent)]
import prototype as p
import pytest
from fastapi import HTTPException

SOURCE={'self-authored':p.sha(b'synthetic-only')}

def scope(n=1):return {'account':'a','strategy':'s','strategy_sha':'b'*64,'run':f'r{n}','fence':1,'day':f'2026-01-{n:02}','operation':'advance'}
def pair(n=1):
    sc=scope(n);d={'scope':{k:sc[v] for k,v in {'account_id':'account','strategy_id':'strategy','run_id':'run','fence':'fence','operation':'operation'}.items()},
      'input':{'rows':[{'value':i,'available_at':'explicit synthetic'} for i in range(n)],'session_date':sc['day']},
      'provenance':{'live_enabled':False,'real_forward_days':0,'observation_references':[{'snapshot_id':k,'snapshot_sha256':v,'synthetic':True} for k,v in SOURCE.items()]}}
    result={'synthetic':True,'live_authorized':False,'effective_forward_days':0,'business_date':sc['day'],'reconciliation':{'status':'EXACT'},'cash':'100.00',
      'canonical_ledger':[{'event_id':str(i),'cash':str(100-i)} for i in range(n)],'canonical_fills':[],'report':{'date':sc['day'],'risk':['synthetic-only']}}
    from apps.api.core import digest
    result['state_sha256']=digest(result);return d,result
@pytest.fixture
def fresh(tmp_path):
    path=tmp_path/'delta.sqlite';c=p.connect(path);p.create(c);c.execute('INSERT INTO governance VALUES(?,?,0,0)',next(iter(SOURCE.items())))
    yield path,c
    c.close()
def committed(c,n=3):
    h=(0,p.ZERO)
    for i in range(1,n+1):h=p.append(c,scope(i),h,pair(i),SOURCE)['head']
    return h

def test_incremental_exact_and_restart(fresh):
    path,c=fresh;h=committed(c)
    with p.transaction(c):
        values=list(p.replay(c,scope(),h))
        assert all(v[2]==[p.canonical(x,k) for x,k in zip(pair(i),('input','result'))] for i,v in enumerate(values,1))
    other=p.connect(path)
    with p.transaction(other):assert p.audit(other,scope(),h)[1]==pair(3)
    other.close()

@pytest.mark.parametrize('old,new',[(True,1),(1,1.0),(0.0,-0.0),({'x':None},{}),({}, {'x':None}),([1,2],[2,1]),([1,2],[1]),({'a':{'b':1}},{'a':{'b':2},'x':None}),([1],[1,True]),({'a':[]},{'a':[None]})])
def test_exact_type_change_and_replacement(old,new):
    change=p.delta(old,new);value=p.apply(old,change);assert p.canonical(value)==p.canonical(new)
    assert p.canonical(value)!=p.canonical(old)

@pytest.mark.parametrize('patch',[['same',1],['append',True,[]],['append',2,[]],['append',1,'bad'],['unknown'],['object',{},['missing']],['replace']])
def test_malformed_patch_rejects(patch):
    with pytest.raises(p.Refusal):p.apply([1],patch)

@pytest.mark.parametrize('field',['account','strategy','strategy_sha','run','fence','day','operation'])
def test_scope_substitution_rejected(fresh,field):
    _,c=fresh;h=committed(c,1);bad=scope(1);bad[field]=2 if field=='fence' else ('gap' if field=='operation' else 'other')
    with pytest.raises((p.Refusal,ValueError)):
        p.append(c,bad,(0,p.ZERO),pair(1),SOURCE)
    assert p.head(c,scope())==h

@pytest.mark.parametrize('fault',['delta','truncated','missing_receipt','parent','before','after','length','source','duplicate_key'])
def test_corruption_is_atomic_and_no_success(fresh,fault):
    _,c=fresh;h=committed(c,3)
    with p.transaction(c):
        row=c.execute('SELECT * FROM records WHERE seq=1').fetchone();c.execute('DROP TRIGGER records_UPDATE')
        if fault=='missing_receipt':
            c.execute('DROP TRIGGER receipts_UPDATE');c.execute("UPDATE receipts SET result_sha=? WHERE run='r1'",('x'*64,))
            c.execute(next(x for x in p.SCHEMA if x.startswith('CREATE TRIGGER receipts_UPDATE')))
        else:
            raw=zlib.decompress(row['packed']);d=json.loads(raw)
            if fault=='truncated':packed=row['packed'][:-1]
            elif fault=='delta':packed=bytes([row['packed'][0]^1])+row['packed'][1:]
            else:
                if fault=='parent':d['parent']='c'*64
                elif fault=='before':d['before'][0]='c'*64
                elif fault=='after':d['after'][0]='c'*64
                elif fault=='length':d['bytes'][0]+=1
                elif fault=='source':d['sources']={'unknown':'a'*64}
                raw=p.canonical(d)
                if fault=='duplicate_key':raw=raw[:-1]+b',"real_days":0}'
                packed=zlib.compress(raw);c.execute('UPDATE records SET sha=?,expanded=? WHERE seq=1',(p.sha((p.sha(raw)+p.sha(zlib.decompress(row['packed_result']))).encode()),len(raw)))
            c.execute('UPDATE records SET packed=? WHERE seq=1',(packed,))
        c.execute(next(x for x in p.SCHEMA if x.startswith('CREATE TRIGGER records_UPDATE')))
        with pytest.raises((p.Refusal,HTTPException)) as caught:p.audit(c,scope(),h)
        assert caught.value is not None
        c.rollback()
    with p.transaction(c):assert p.audit(c,scope(),h)[1]==pair(3)

@pytest.mark.parametrize('fault',['after_record','before_commit'])
def test_fault_rolls_back_and_lost_response_repeat(fresh,fault):
    _,c=fresh;h=committed(c,1)
    def inject(phase):
        if phase==fault:raise RuntimeError('synthetic fault')
    with pytest.raises(RuntimeError):p.append(c,scope(2),h,pair(2),SOURCE,fault=inject)
    assert p.head(c,scope())==h and p.capacity(c)['records']==1
    value=p.append(c,scope(2),h,pair(2),SOURCE)
    assert p.append(c,scope(2),h,pair(2),SOURCE)=={'duplicate':True,'head':value['head']}
    assert p.capacity(c)['records']==2

@pytest.mark.parametrize('phase',['after_record','before_commit'])
def test_process_death_and_explicit_restart(fresh,phase):
    path,c=fresh;h=committed(c,1)
    script="import checks,prototype as p,os,sys,json;c=p.connect(sys.argv[1]);p.append(c,checks.scope(2),tuple(json.loads(sys.argv[2])),checks.pair(2),checks.SOURCE,fault=lambda stage:os._exit(37) if stage==sys.argv[3] else None)"
    child=subprocess.run([sys.executable,'-c',script,str(path),json.dumps(h),phase],cwd=Path(__file__).parent,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,timeout=20)
    assert child.returncode==37,child.stderr.decode()
    assert p.head(c,scope())==h and p.capacity(c)['records']==1
    assert not p.append(c,scope(2),h,pair(2),SOURCE)['duplicate']


def test_concurrent_append_same_head_and_same_identity(fresh):
    path,c=fresh;h=committed(c,1);barrier=threading.Barrier(2)
    def run(_):
        cc=p.connect(path);barrier.wait()
        try:return p.append(cc,scope(2),h,pair(2),SOURCE)
        finally:cc.close()
    with ThreadPoolExecutor(2) as pool:values=list(pool.map(run,range(2)))
    assert sorted(v['duplicate'] for v in values)==[False,True];assert p.capacity(c)['records']==2


def test_withdrawal_between_preparation_and_publish_and_restore(fresh):
    path,c=fresh;h=committed(c,2);candidate=pair(3);other=p.connect(path)
    other.execute('UPDATE governance SET revoked=1,generation=generation+1');other.close()
    with pytest.raises(p.Refusal,match='SOURCE_UNAVAILABLE'):p.append(c,scope(3),h,candidate,SOURCE)
    assert p.head(c,scope())==h
    with pytest.raises(p.Refusal,match='SOURCE_UNAVAILABLE'):
        with p.transaction(c):p.audit(c,scope(),h)
    c.execute('UPDATE governance SET revoked=0,generation=generation+1')
    assert p.capacity(c)['records']==2  # Restore alone does not execute anything.
    assert p.append(c,scope(3),h,candidate,SOURCE)['head'][0]==3


def test_concurrent_withdrawal_serializes_then_invalidates_next_audit(fresh):
    path,c=fresh;h=committed(c,1);entered=threading.Event();release=threading.Event()
    def run():
        cc=p.connect(path)
        def hook(phase):
            if phase=='before_commit':entered.set();assert release.wait(5)
        try:return p.append(cc,scope(2),h,pair(2),SOURCE,fault=hook)
        finally:cc.close()
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(run);assert entered.wait(5);other=p.connect(path)
        with pytest.raises(sqlite3.OperationalError,match='locked'):other.execute('UPDATE governance SET revoked=1,generation=generation+1')
        release.set();new=future.result(timeout=5);other.execute('UPDATE governance SET revoked=1,generation=generation+1');other.close()
    with p.transaction(c),pytest.raises(p.Refusal,match='SOURCE_UNAVAILABLE'):p.audit(c,scope(),new['head'])


def test_limits_fail_before_publication(fresh,monkeypatch):
    _,c=fresh;h=committed(c,1)
    original=p.Meter.charge
    def charge(self,kind,n):
        if kind=='canonical_rebuilt':n+=p.chain.MAX_READ_BYTES
        return original(self,kind,n)
    monkeypatch.setattr(p.Meter,'charge',charge)
    with pytest.raises(p.Refusal,match='WORK_BYTES'):p.append(c,scope(2),h,pair(2),SOURCE)
    assert p.head(c,scope())==h


def test_compression_bomb_refused_by_size_and_immutable_trigger(fresh):
    _,c=fresh;h=committed(c,1)
    with pytest.raises(sqlite3.IntegrityError):c.execute("UPDATE records SET day='x'")
    row=dict(c.execute('SELECT * FROM records').fetchone());row['packed']=zlib.compress(b'x'*(p.MAX_PACKET+1));row['expanded']=10
    with pytest.raises(p.Refusal,match='STREAM'):p.unpack(row,p.Meter())


def test_rollback_requires_external_expected_head_not_self_report(fresh):
    _,c=fresh;old=committed(c,1)
    c.execute('BEGIN IMMEDIATE');c.execute('SAVEPOINT simulated_uncommitted_state');c.rollback()
    # An old expected head is insufficient to detect a complete matching old DB.
    with p.transaction(c):assert p.audit(c,scope(),old) is not None
    with p.transaction(c),pytest.raises(p.Refusal,match='HEAD'):p.audit(c,scope(),(2,'d'*64))


def test_second_frame_cannot_be_swapped_or_truncated(fresh):
    _,c=fresh;h=committed(c,2);rows=c.execute('SELECT * FROM records ORDER BY seq').fetchall()
    row=dict(rows[1]);row['expanded_result']=rows[0]['expanded_result'];row['packed_result']=rows[0]['packed_result']
    with pytest.raises(p.Refusal,match='FRAME_CONFUSION'):p.unpack(row,p.Meter())
    row=dict(rows[1]);row['packed_result']=row['packed_result'][:-1]
    with pytest.raises(p.Refusal,match='STREAM'):p.unpack(row,p.Meter())


def test_source_content_changed_and_prior_ledger_rewrite_refused(fresh):
    _,c=fresh;h=committed(c,1)
    c.execute('UPDATE governance SET content_sha=?,generation=generation+1',('f'*64,))
    with pytest.raises(p.Refusal,match='SOURCE_UNAVAILABLE'):p.append(c,scope(2),h,pair(2),SOURCE)
    c.execute('UPDATE governance SET content_sha=?,generation=generation+1',(SOURCE['self-authored'],))
    current=pair(2);current[1]['canonical_ledger'][0]['cash']='999'
    from apps.api.core import digest
    current[1]['state_sha256']=digest({k:v for k,v in current[1].items() if k!='state_sha256'})
    with pytest.raises(p.Refusal,match='LEDGER_PREFIX'):p.append(c,scope(2),h,current,SOURCE)
    assert p.head(c,scope())==h


def test_after_commit_process_exit_and_duplicate_without_reexecution(fresh):
    path,c=fresh;h=committed(c,1)
    script="import checks,prototype as p,os,sys,json;c=p.connect(sys.argv[1]);p.append(c,checks.scope(2),tuple(json.loads(sys.argv[2])),checks.pair(2),checks.SOURCE);os._exit(38)"
    child=subprocess.run([sys.executable,'-c',script,str(path),json.dumps(h)],cwd=Path(__file__).parent,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,timeout=20)
    assert child.returncode==38,child.stderr.decode()
    assert p.append(c,scope(2),h,pair(2),SOURCE)['duplicate'] is True
    assert p.capacity(c)['records']==2


@pytest.mark.parametrize('wrong',[True,1.0])
def test_embedded_scope_exact_types(fresh,wrong):
    _,c=fresh;current=pair(1);current[0]['scope']['fence']=wrong
    with pytest.raises(p.Refusal,match='INPUT_SCOPE'):p.append(c,scope(),(0,p.ZERO),current,SOURCE)
    assert p.head(c,scope())==(0,p.ZERO)


def test_single_meter_includes_both_audits_pack_and_duplicate(fresh,monkeypatch):
    _,c=fresh;created=[];init=p.Meter.__init__;audits=[];packs=[];audit=p.audit;pack=p.pack
    def start(self):init(self);created.append(self)
    def observe_audit(*args,**kw):audits.append(kw['meter']);return audit(*args,**kw)
    def observe_pack(*args,**kw):packs.append(kw['meter']);return pack(*args,**kw)
    monkeypatch.setattr(p.Meter,'__init__',start);monkeypatch.setattr(p,'audit',observe_audit);monkeypatch.setattr(p,'pack',observe_pack)
    p.append(c,scope(),(0,p.ZERO),pair(),SOURCE)
    assert len(created)==1 and audits==[created[0],created[0]] and packs==[created[0]]
    assert created[0].counts['canonical_rebuilt']>sum(len(p.canonical(x,k)) for x,k in zip(pair(),('input','result')))
    p.append(c,scope(),(0,p.ZERO),pair(),SOURCE);assert len(created)==2


def test_final_deadline_before_commit(fresh,monkeypatch):
    _,c=fresh;original=p.time.monotonic;offset=[0.0]
    monkeypatch.setattr(p.time,'monotonic',lambda:original()+offset[0])
    def fault(phase):
        if phase=='before_commit':offset[0]=p.chain.SECONDS+1
    with pytest.raises(p.Refusal,match='WORK_TIME'):p.append(c,scope(),(0,p.ZERO),pair(),SOURCE,fault=fault)
    assert p.head(c,scope())==(0,p.ZERO)
