"""Bounded raw-byte reuse, never reuse of lineage or authorization verdicts."""
from contextlib import nullcontext
import sqlite3
import sys

import pytest
from fastapi import HTTPException

from apps.api import shadow_segmented_result as segments, shadow_prestate_inputs as archive
from apps.api import shadow_parent_chain as chain, shadow_inputs as inputs
from tests.test_shadow_parent_handoff import (
    completed_case, stored, rollback_damage, fingerprint, encoded_call,
)

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='managed Linux synthetic only')


def test_same_result_exact_bytes_actual_sql_savings_and_full_reference_charges(completed_case):
    with stored(completed_case) as (c, s, rows):
        row=rows[-1];before=fingerprint(c)
        baseline=chain.Budget()
        expected=segments.encode(segments.load(c,s,row,budget=baseline))
        segments.load(c,s,row,budget=baseline)
        budget=chain.Budget();queries=[]
        c.set_trace_callback(queries.append)
        try:
            with segments._verified_block_reads(c,budget):
                context=budget._segmented_block_reads
                assert segments.encode(segments.load(c,s,row,budget=budget))==expected
                initial_queries=len(queries)
                assert segments.encode(segments.load(c,s,row,budget=budget))==expected
                hit_queries=queries[initial_queries:]
                assert not any('SELECT meta,packed FROM '+segments.BLOCKS in q for q in hit_queries)
                assert any('SELECT binding,manifest,reference FROM '+segments.RECORDS in q for q in hit_queries)
                assert 0<context.bytes<=2*1024*1024 and len(context.items)<=32
        finally:c.set_trace_callback(None)
        manifest=inputs.decode(c.execute(f'SELECT manifest FROM {segments.RECORDS} WHERE run_id=?',(row['id'],)).fetchone()[0])
        avoided=sum(sum(c.execute(f'SELECT length(meta),length(packed) FROM {segments.BLOCKS} WHERE account=? AND sha=?',
                                 (s['account_id'],p['sha256'])).fetchone()) for p in manifest['chunks'])
        assert baseline.bytes-budget.bytes==avoided
        assert budget.references==baseline.references==2*(1+len(manifest['chunks']))
        assert context.closed and not context.items and context.bytes==0
        assert not hasattr(budget,'_segmented_block_reads') and fingerprint(c)==before


@pytest.mark.parametrize('boundary',['exact','bytes','references','nodes','deadline'])
def test_hits_still_enforce_original_budgets(completed_case, monkeypatch, boundary):
    with stored(completed_case) as (c,s,rows):
        budget=chain.Budget()
        with segments._verified_block_reads(c,budget):
            segments.load(c,s,rows[-1],budget=budget)
            start=budget.bytes
            segments.load(c,s,rows[-1],budget=budget)
            cost=budget.bytes-start
            if boundary in ('exact','bytes'):budget.bytes=chain.MAX_READ_BYTES-cost+(boundary=='bytes')
            elif boundary=='references':budget.references=chain.MAX_REFERENCES
            elif boundary=='nodes':budget.nodes=chain.MAX_NODES+1
            else:monkeypatch.setattr(chain.time,'monotonic',lambda:budget.started+chain.SECONDS+1)
            if boundary=='exact':
                segments.load(c,s,rows[-1],budget=budget)
                assert budget.bytes==chain.MAX_READ_BYTES
            else:
                with pytest.raises(HTTPException) as caught:segments.load(c,s,rows[-1],budget=budget)
                assert caught.value.detail['code']==('SHADOW_INPUT_PARENT_TIME_BUDGET' if boundary=='deadline' else 'SHADOW_INPUT_PARENT_BUDGET')


def test_context_identity_invalidation_and_bounded_eviction(completed_case, monkeypatch):
    with stored(completed_case) as (c,s,rows):
        budget=chain.Budget();before=fingerprint(c)
        with segments._verified_block_reads(c,budget):
            context=budget._segmented_block_reads
            segments.load(c,s,rows[-1],budget=budget)
            key,raw=next(iter(context.items.items()))
            assert context.get(c,budget,'different-synthetic-account',key[2]) is None
            for connection,b in ((object(),budget),(c,chain.Budget())):
                with pytest.raises(HTTPException,match='REUSE_CONTEXT'):context.get(connection,b,key[1],key[2])
            with monkeypatch.context() as patch:
                patch.setattr(segments.threading,'get_ident',lambda:-1)
                with pytest.raises(HTTPException,match='REUSE_CONTEXT'):context.get(c,budget,key[1],key[2])
            with monkeypatch.context() as patch:
                patch.setattr(segments.os,'getpid',lambda:-1)
                with pytest.raises(HTTPException,match='REUSE_CONTEXT'):context.get(c,budget,key[1],key[2])
            with pytest.raises(HTTPException,match='REUSE_NESTED_BUDGET'):
                with segments._verified_block_reads(c,budget):pass
        assert context.closed and not context.items and not hasattr(budget,'_segmented_block_reads')
        with pytest.raises(HTTPException,match='REUSE_CONTEXT'):context.get(c,budget,key[1],key[2])
        for fault in ('write','schema'):
            with rollback_damage(c):
                with pytest.raises(HTTPException,match='REUSE_CONTEXT'):
                    with segments._verified_block_reads(c,budget):
                        context=budget._segmented_block_reads
                        segments.load(c,s,rows[-1],budget=budget)
                        if fault=='write':c.execute('UPDATE shadow_daily_runs SET fence=fence WHERE id=?',(rows[0]['id'],))
                        else:c.execute('CREATE TABLE self_authored_reuse_probe(x)')
                        segments.load(c,s,rows[-1],budget=budget)
                assert context.closed and not context.items and not hasattr(budget,'_segmented_block_reads')
        assert fingerprint(c)==before


def test_fixed_cache_is_bounded_and_evicted_blocks_are_reread(completed_case):
    with stored(completed_case) as (c,s,rows):
        budget=chain.Budget()
        with segments._verified_block_reads(c,budget):
            context=budget._segmented_block_reads
            first=None
            # Immutable self-authored bytes exercise the actual byte cap.
            for n in range(18):
                raw=bytes([n])*segments.BLOCK;sha=segments.digest(raw)
                if first is None:first=sha
                context.remember(c,budget,s['account_id'],sha,raw)
                assert context.bytes<=2*1024*1024 and len(context.items)<=32
            assert context.get(c,budget,s['account_id'],first) is None
            for n in range(33):
                raw=f'self-authored small block {n}'.encode();sha=segments.digest(raw)
                if n==0:first_small=sha
                context.remember(c,budget,s['account_id'],sha,raw)
                assert context.bytes<=2*1024*1024 and len(context.items)<=32
            assert len(context.items)==32 and context.get(c,budget,s['account_id'],first_small) is None
            expected=segments.encode(segments.load(c,s,rows[-1]))
            assert segments.encode(segments.load(c,s,rows[-1],budget=budget))==expected


@pytest.mark.parametrize('damage',['block','manifest','reference'])
def test_new_traversal_rereads_damaged_records_or_blocks(completed_case,damage):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c);row=rows[-1]
        budget=chain.Budget()
        with segments._verified_block_reads(c,budget):segments.load(c,s,row,budget=budget)
        with rollback_damage(c):
            if damage=='block':
                m=inputs.decode(c.execute(f'SELECT manifest FROM {segments.RECORDS} WHERE run_id=?',(row['id'],)).fetchone()[0])
                c.execute(f'DROP TRIGGER {segments.BLOCKS}_no_update')
                c.execute(f'UPDATE {segments.BLOCKS} SET packed=? WHERE account=? AND sha=?',(b'corrupt synthetic block',s['account_id'],m['chunks'][0]['sha256']))
                c.execute(segments.DDL[segments.BLOCKS+'_no_update'])
            else:
                c.execute(f'DROP TRIGGER {segments.RECORDS}_no_update')
                c.execute(f'UPDATE {segments.RECORDS} SET {damage}=? WHERE run_id=?',(b'{}',row['id']))
                c.execute(segments.DDL[segments.RECORDS+'_no_update'])
            with pytest.raises(HTTPException):
                with segments._verified_block_reads(c,budget):segments.load(c,s,row,budget=budget)
            assert not hasattr(budget,'_segmented_block_reads')
        assert fingerprint(c)==before


def test_actual_traversal_equal_to_uncached_and_contexts_do_not_escape(completed_case,monkeypatch):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c);old=chain.Budget()
        with monkeypatch.context() as patch:
            patch.setattr(segments,'_verified_block_reads',lambda *a:nullcontext())
            expected=encoded_call(archive._verify(c,s,rows[-1],budget=old))
        current=chain.Budget()
        actual=encoded_call(archive._verify(c,s,rows[-1],budget=current))
        assert actual==expected and current.bytes<=old.bytes
        assert (current.nodes,current.references)==(old.nodes,old.references)
        assert not hasattr(current,'_segmented_block_reads') and fingerprint(c)==before


def test_concurrent_write_blocked_while_cached_snapshot_is_checked(completed_case):
    _,app,_=completed_case
    with stored(completed_case) as (c,s,rows):
        budget=chain.Budget();before=fingerprint(c)
        with segments._verified_block_reads(c,budget):
            expected=segments.encode(segments.load(c,s,rows[-1],budget=budget))
            # Only this fixture's new private database; a second connection cannot
            # mutate the managed BEGIN IMMEDIATE publication snapshot.
            with sqlite3.connect(app.state.var_dir/'business.sqlite',timeout=0) as other:
                with pytest.raises(sqlite3.OperationalError,match='locked'):
                    other.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE id=?',(rows[-1]['id'],))
            assert segments.encode(segments.load(c,s,rows[-1],budget=budget))==expected
        assert fingerprint(c)==before
