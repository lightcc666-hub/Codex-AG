"""Isolated synchronous one-transaction history witness; never production install.

Reuses the original full ancestry audit and Budget. Only proven scalar row facts
cross into the same call's outer history checks; no persistent/checkpoint grants.
The experimental installer is process-global, with thread-local active scopes.
"""
from contextlib import contextmanager
import json
import os
import threading

from apps.api import shadow_runtime as rt, shadow_prestate_inputs as archive
from apps.api import shadow_unique_inputs as unique, shadow_parent_chain as chain
from apps.api import shadow_inputs as inputs
from apps.api.core import digest
from apps.api.shadow_admission import require_synthetic_result

OLD_HISTORY=rt.check_history
OLD_NODE=unique._verified_node
_local=threading.local()
_lock=threading.Lock()
_active=0


def require(ok,code):
    if not ok:inputs.reject('EXPERIMENTAL_HISTORY_WITNESS_'+code)


class _Scope:
    def __init__(self,c,s):
        require(c.in_transaction,'TRANSACTION')
        self.connection=c;self.strategy_id=s['id'];self.strategy_sha=s['sha']
        self.owner=(os.getpid(),threading.get_ident());self.changes=c.total_changes
        self.schema=c.execute('PRAGMA schema_version').fetchone()[0]
        self.version=c.execute('PRAGMA data_version').fetchone()[0]
        self.pending={};self.bytes=0;self.closed=False;self.budget=None

    def check(self,c):
        require(not self.closed and c is self.connection and c.in_transaction
                and self.owner==(os.getpid(),threading.get_ident())
                and c.total_changes==self.changes
                and c.execute('PRAGMA schema_version').fetchone()[0]==self.schema
                and c.execute('PRAGMA data_version').fetchone()[0]==self.version,'CONTEXT')

    def capture(self,c,s,row,budget,value):
        self.check(c)
        require(s['id']==self.strategy_id and s['sha']==self.strategy_sha,'STRATEGY')
        if self.budget is None:self.budget=budget
        require(budget is self.budget,'BUDGET')
        _,_,data,public=value
        require(row['status'] in chain.TERMINAL and isinstance(public,dict),'TERMINAL')
        require_synthetic_result(public)
        require(data.get('synthetic') is True and data.get('real_forward_verified') is False
                and data.get('valid_forward_observation') is False and data.get('mode')==public.get('mode')
                and isinstance(data.get('exclusion_reasons'),list)
                and 'SYNTHETIC_SOFTWARE_ONLY' in data['exclusion_reasons'],'PROVENANCE')
        # OLD_NODE has fully decoded the result and validated its manifest public
        # digest and original commit receipt. Retain immutable scalars from that
        # exact verified row, never a mutable public object or a source grant.
        witness=(unique._history_identity(row),data['result_ref']['public_sha256'],public['mode'])
        raw=inputs.encode([list(witness[0]),witness[1],witness[2]])
        require(len(raw)<=4096 and row['id'] not in self.pending and len(self.pending)<chain.MAX_NODES,'BOUNDS')
        self.bytes+=len(raw);require(self.bytes<=128*1024,'BOUNDS')
        budget.charge(len(raw))  # actual added scalar-witness serialization
        self.pending[row['id']]=witness

    def consume(self,c,row):
        self.check(c);witness=self.pending.pop(row['id'],None)
        require(witness is not None and witness[0]==unique._history_identity(row),'ROW')
        return witness[1]

    def close(self):
        self.pending.clear();self.closed=True


def _observed_node(c,s,row,budget,**kw):
    value=OLD_NODE(c,s,row,budget,**kw)
    scope=getattr(_local,'scope',None)
    if scope is not None:scope.capture(c,s,row,budget,value)
    return value


def history(c,identifier):
    # Limited to one actual DIRECT history. Other existing modes retain their
    # exact normal implementation; no request option can inject a witness.
    strategy_ids=[r[0] for r in c.execute("SELECT DISTINCT strategy_id FROM shadow_daily_runs WHERE account_id=? AND status IN ('COMPLETED','RECONCILED_MISSING')",(identifier,))]
    if len(strategy_ids)!=1:return OLD_HISTORY(c,identifier)
    s=rt.strategy(c,strategy_ids[0],hydrate=False)
    if archive.handoff_mode(s)!=archive.DIRECT_HANDOFF:return OLD_HISTORY(c,identifier)
    require(getattr(_local,'scope',None) is None,'NESTED')
    scope=_Scope(c,s)
    global _active
    with _lock:_active+=1
    _local.scope=scope
    try:
        # Complete original traversal/coverage/commit events, under ONE original
        # budget, must succeed before any witness is consumed by outer checks.
        archive.verify_history(c,s)
        scope.check(c)
        previous='GENESIS';count=0;committed={}
        for row in c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq',(identifier,)):
            body={'account_id':row['account_id'],'at':row['at'],'kind':row['kind'],'data':json.loads(row['data']),'previous_sha':row['previous_sha']}
            if row['previous_sha']!=previous or digest(body)!=row['sha']:rt.fail('SHADOW_EVENT_HISTORY_INTEGRITY','账户事件链不一致')
            previous=row['sha'];count+=1
            if row['kind'] in ('DAILY_RUN_COMMITTED','GAP_RECOVERY_COMMITTED'):
                item=body['data'];run_id=item['run_id']
                if run_id in committed:rt.fail('SHADOW_DAILY_COMMIT_INTEGRITY','同日存在重复提交事件')
                committed[run_id]=(row['kind'],item)
        seen=set()
        for row in c.execute('SELECT * FROM shadow_daily_runs WHERE account_id=?',(identifier,)):
            if row['status'] not in chain.TERMINAL:
                if row['id'] in committed:rt.fail('SHADOW_DAILY_COMMIT_INTEGRITY','已提交日状态被改写')
                continue
            sha=scope.consume(c,row)
            kind='DAILY_RUN_COMMITTED' if row['status']=='COMPLETED' else 'GAP_RECOVERY_COMMITTED'
            stored=committed.get(row['id'])
            if not stored or stored[0]!=kind or stored[1]['fence']!=row['fence'] or stored[1]['result_sha256']!=sha:
                rt.fail('SHADOW_DAILY_COMMIT_INTEGRITY','日结果与不可变提交事件不一致')
            seen.add(row['id'])
        require(not scope.pending,'COVERAGE')
        if seen!=set(committed):rt.fail('SHADOW_DAILY_COMMIT_INTEGRITY','已提交日记录缺失')
        # Retain the complete original state hydration and reconciliation. This
        # prototype does not merge mutable state checks with the earlier pass.
        for row in c.execute('SELECT id FROM shadow_strategies WHERE account_id=?',(identifier,)):
            current=rt.strategy(c,row['id']);state=current['state']
            if state:
                engine=state['engine_result'];require_synthetic_result(engine)
                if engine.get('state_sha256')!=digest({k:v for k,v in engine.items() if k!='state_sha256'}):rt.fail('SHADOW_STATE_INTEGRITY','已保存影子状态摘要不一致')
                if state['accepted_rows']!=engine['accepted_rows'] or state['accepted_batches']!=engine['accepted_batches'] or state['session_date']!=engine['business_date']:rt.fail('SHADOW_STATE_INTEGRITY','持久账户与已对账前缀不一致')
                if engine['reconciliation']['status']!='EXACT':rt.fail('SHADOW_RECONCILIATION_REQUIRED','当前账本未精确对账')
        scope.check(c)
        return {'status':'VERIFIED','events':count,'event_head_sha256':previous}
    finally:
        scope.close();_local.scope=None
        with _lock:_active-=1


@contextmanager
def installed():
    with _lock:
        require(_active==0 and rt.check_history is OLD_HISTORY and unique._verified_node is OLD_NODE,'INSTALL')
        rt.check_history=history;unique._verified_node=_observed_node
    try:yield
    finally:
        # Misuse is rejected, but never leave experimental global hooks installed
        # after raising. Callers must join every request before normal teardown.
        with _lock:
            active=_active
            rt.check_history=OLD_HISTORY;unique._verified_node=OLD_NODE
        require(active==0,'ACTIVE_ON_RESTORE')
