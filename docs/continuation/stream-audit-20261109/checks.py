"""Explicit isolated prototype tests; not discovered as production tests."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import zlib

# Existing shared fixtures use sibling test-module imports. This explicit
# experimental entry lives outside pytest.ini's production tests directory.
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'tests'))

import pytest
from fastapi import HTTPException
from apps.api import shadow_prestate_inputs as archive, shadow_parent_chain as chain
from apps.api import shadow_segmented_result as segments, shadow_inputs as inputs
from apps.api import shadow_unique_inputs as unique
from tests import test_shadow_parent_handoff as original
from tests.test_shadow_parent_handoff import completed_case, stored, fingerprint, rollback_damage, encoded_call


def module(name):
    spec=importlib.util.spec_from_file_location('isolated_'+name,Path(__file__).with_name(name+'.py'))
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value

prototype=module('prototype');Meter=module('work_meter').Meter
pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='isolated managed Linux synthetic prototype')


def test_complete_result_same_single_budget_and_actual_work(completed_case):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c);baseline=chain.Budget();a=Meter()
        with a.observe():expected=encoded_call(archive._verify(c,s,rows[-1],budget=baseline))
        current=chain.Budget();b=Meter()
        with prototype.installed(),b.observe():actual=encoded_call(archive._verify(c,s,rows[-1],budget=current))
        assert actual==expected and fingerprint(c)==before
        assert current.nodes==baseline.nodes==3
        assert current.references==baseline.references+2  # Additional persistent records, never fewer references.
        assert current.bytes<baseline.bytes
        assert a.counts['zlib_output_bytes']==b.counts['zlib_output_bytes']
        assert a.counts['zlib_input_calls']==b.counts['zlib_input_calls']
        assert b.counts['json_direct_iterencode_bytes']<a.counts['json_direct_iterencode_bytes']
        assert archive._ParentHandoff is prototype.OriginalHandoff


@pytest.mark.parametrize('when',['after_capture','before_consume','after_consume','accepted_rows'])
def test_shared_nested_mutation_rejected_before_edge_finishes(completed_case,monkeypatch,when):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c);seen=[]
        with prototype.installed(),monkeypatch.context() as patch:
            if when=='after_capture':
                remember=prototype.DirectHandoff.remember
                def mutate(self,connection,strategy,row,public,budget):
                    remember(self,connection,strategy,row,public,budget)
                    if not seen:seen.append(True);public['canonical_ledger'].append({'self_authored':'bad'})
                patch.setattr(prototype.DirectHandoff,'remember',mutate)
            elif when=='before_consume':
                consume=prototype.DirectHandoff._public
                def mutate(self,c,row,data,**kw):
                    item=self.pending.get(row['id'])
                    if item is not None and not seen:
                        seen.append(True);item[1]['canonical_ledger'].append({'self_authored':'bad'})
                    return consume(self,c,row,data,**kw)
                patch.setattr(prototype.DirectHandoff,'_public',mutate)
            elif when=='after_consume':
                consume=prototype.DirectHandoff._public
                def mutate(self,*a,**kw):
                    public=consume(self,*a,**kw)
                    if self.transfers and not seen:seen.append(True);public['canonical_ledger'].append({'self_authored':'bad'})
                    return public
                patch.setattr(prototype.DirectHandoff,'_public',mutate)
            else:
                arguments=archive._arguments
                def mutate(*a,**kw):
                    value=arguments(*a,**kw)
                    if value['previous'] is not None and not seen:
                        seen.append(True);value['previous']['accepted_rows'].append({'self_authored':'bad'})
                    return value
                patch.setattr(archive,'_arguments',mutate)
            with pytest.raises(HTTPException) as caught:archive.for_run(c,s,rows[-1])
            assert caught.value.detail['code'].endswith({'after_capture':'FULL_PARENT','before_consume':'HANDOFF_SHA',
                'after_consume':'PARENT_IDENTITY','accepted_rows':'FULL_PARENT'}[when])
        assert seen and fingerprint(c)==before
        assert archive._ParentHandoff is prototype.OriginalHandoff


@pytest.mark.parametrize('damage',['truncated','trailing','missing_block','receipt'])
def test_incomplete_or_corrupt_content_is_not_certified(completed_case,damage):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c)
        with rollback_damage(c):
            if damage in ('truncated','trailing'):
                key=c.execute(f'SELECT doc_sha FROM {archive.BINDINGS} WHERE run_id=?',(rows[0]['id'],)).fetchone()[0]
                raw=c.execute(f'SELECT packed FROM {archive.DOCS} WHERE sha=?',(key,)).fetchone()[0]
                c.execute(f'DROP TRIGGER {archive.DOCS}_no_update')
                c.execute(f'UPDATE {archive.DOCS} SET packed=? WHERE sha=?',(raw[:-1] if damage=='truncated' else raw+b'trailing',key))
                c.execute(archive.DDL[archive.DOCS+'_no_update'])
            elif damage=='missing_block':
                manifest=inputs.decode(c.execute(f'SELECT manifest FROM {segments.RECORDS} WHERE run_id=?',(rows[0]['id'],)).fetchone()[0])
                c.execute(f'DROP TRIGGER {segments.BLOCKS}_no_delete')
                c.execute(f'DELETE FROM {segments.BLOCKS} WHERE account=? AND sha=?',(s['account_id'],manifest['chunks'][0]['sha256']))
                c.execute(segments.DDL[segments.BLOCKS+'_no_delete'])
            else:
                c.execute(f'DROP TRIGGER {archive.COMMITS}_no_update')
                c.execute(f'UPDATE {archive.COMMITS} SET content=? WHERE run_id=?',(b'{}',rows[0]['id']))
                c.execute(archive.DDL[archive.COMMITS+'_no_update'])
            with prototype.installed(),pytest.raises(HTTPException) as caught:archive.for_run(c,s,rows[-1])
            assert caught.value.detail['code'].endswith('STREAM' if damage in ('truncated','trailing')
                else 'BLOCK_MISSING_OR_BOUNDS' if damage=='missing_block' else 'COMMIT')
        assert fingerprint(c)==before


def test_truncated_coverage_deadline_and_original_limits(completed_case):
    with stored(completed_case) as (c,s,rows),prototype.installed():
        with pytest.raises(HTTPException,match='HISTORY_COVERAGE'):
            archive._verify(c,s,rows[-1],history_rows=rows[::-1][:-1])
        for fault in ('bytes','nodes','references','time'):
            budget=chain.Budget()
            if fault=='bytes':budget.bytes=chain.MAX_READ_BYTES
            elif fault=='nodes':budget.nodes=chain.MAX_NODES
            elif fault=='references':budget.references=chain.MAX_REFERENCES
            else:budget.started-=chain.SECONDS+1
            with pytest.raises(HTTPException):archive._verify(c,s,rows[-1],budget=budget)


def test_actual_mid_read_write_and_receipt_changes_rejected(completed_case,monkeypatch):
    with prototype.installed():original.test_actual_traversal_refuses_writes_or_schema_change_after_first_remember(completed_case,monkeypatch)


def test_withdrawal_rechecked_on_new_call(completed_case,monkeypatch):
    with prototype.installed():original.test_source_admission_is_fresh_after_success_and_all_parent_hits(completed_case,monkeypatch)


def test_competing_writer_blocked_and_each_read_starts_fresh(completed_case):
    _,app,_=completed_case
    with stored(completed_case) as (c,s,rows),prototype.installed():
        before=fingerprint(c);expected=encoded_call(archive.for_run(c,s,rows[-1]))
        with sqlite3.connect(app.state.var_dir/'business.sqlite',timeout=0) as other:
            with pytest.raises(sqlite3.OperationalError,match='locked'):
                other.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE id=?',(rows[0]['id'],))
        assert encoded_call(archive.for_run(c,s,rows[-1]))==expected and fingerprint(c)==before


def test_contexts_and_observers_restore_after_exception_and_nested_attempt(completed_case,monkeypatch):
    originals=(json.dumps,json.loads,json.JSONEncoder.iterencode,hashlib.sha256,zlib.decompressobj)
    contexts=[];init=prototype.DirectHandoff.__init__
    def track(self,*a):init(self,*a);contexts.append(self)
    monkeypatch.setattr(prototype.DirectHandoff,'__init__',track)
    with stored(completed_case) as (c,s,rows):
        with pytest.raises(HTTPException):
            with prototype.installed(),Meter().observe():
                with pytest.raises(AssertionError):
                    with prototype.installed():pass
                b=chain.Budget();b.bytes=chain.MAX_READ_BYTES
                archive._verify(c,s,rows[-1],budget=b)
    assert contexts and all(x.closed and not x.pending for x in contexts)
    assert originals==(json.dumps,json.loads,json.JSONEncoder.iterencode,hashlib.sha256,zlib.decompressobj)
    assert archive._ParentHandoff is prototype.OriginalHandoff


def test_meter_counts_stages_without_double_counting_json_dumps():
    meter=Meter();raw='自行编写样例'.encode();packed=zlib.compress(raw)
    with meter.observe():
        dumped=json.dumps({'x':'字'},ensure_ascii=False);assert json.loads(dumped)=={'x':'字'}
        direct=''.join(json.JSONEncoder(ensure_ascii=False).iterencode({'y':[1]}))
        h=hashlib.sha256(b'123');h.update(b'45');result=h.hexdigest()
        dec=zlib.decompressobj();assert dec.decompress(packed,len(raw)+1)==raw and dec.eof
    assert result==hashlib.sha256(b'12345').hexdigest()
    assert meter.counts['json_dumps_bytes']==len(dumped.encode())
    assert meter.counts['json_direct_iterencode_bytes']==len(direct.encode())
    assert meter.counts['json_loads_bytes']==len(dumped.encode())
    assert meter.counts['sha256_bytes']==3 and meter.counts['sha256_update_bytes']==2
    assert meter.counts['zlib_input_bytes']==len(packed) and meter.counts['zlib_output_bytes']==len(raw)
