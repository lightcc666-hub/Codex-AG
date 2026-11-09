"""Isolated experiment, NOT an API, production mode or reusable certificate.

One synchronous audit passes a decoded public projection only to its immediate
parent check. No early JSON roundtrip or cross-call cache. The production traversal,
single original budget, all input/result/source/receipt checks remain in place.
"""
from contextlib import contextmanager
import json
import os
import threading

from apps.api import shadow_prestate_inputs as archive, shadow_unique_inputs as unique
from apps.api import shadow_inputs as inputs, shadow_segmented_result as segments
from apps.api.core import digest

OriginalHandoff=archive._ParentHandoff


def record(c,s,row,budget):
    """Recheck the persistent binding/manifest/reference at consumption time.

    Full block bytes were already authenticated in the same transaction. This
    additional read is fully charged; it is not an authority cached by run ID.
    """
    segments.schema(c)
    expected=inputs.encode(segments.binding(s,row));data=json.loads(row['content'])
    segments.require(row['status'] in ('COMPLETED','RECONCILED_MISSING') and 'result' not in data,'RESULT_AUTHORITY')
    sizes=c.execute(f'SELECT account,length(binding),length(manifest),length(reference) FROM {segments.RECORDS} WHERE run_id=?',(row['id'],)).fetchone()
    segments.require(sizes is not None and sizes[0]==s['account_id'] and 0<sizes[1]<=16384
                     and 0<sizes[2]<=16384 and 0<sizes[3]<=2048,'RECORD_MISSING_OR_BOUNDS')
    budget.charge(sum(sizes[1:]),1)
    stored=c.execute(f'SELECT binding,manifest,reference FROM {segments.RECORDS} WHERE run_id=?',(row['id'],)).fetchone()
    segments.require(stored[0]==expected,'BINDING')
    manifest=inputs.decode(stored[1]);segments.check_manifest(manifest,inputs.decode(expected))
    segments.require(stored[2]==inputs.encode(segments.reference(row,manifest))
                     and stored[2]==inputs.encode(data.get('result_ref')),'REFERENCE')
    return manifest


class DirectHandoff(OriginalHandoff):
    """Private mutable values; never expose this class to request/plugin input.

    No claim of immutable objects or reliable transaction-generation fencing.
    All supported callers are fixed, synchronous, nonmutating production reads.
    The bound is at most two already-verified <=3MiB decoded result projections;
    it is not a claim about total Python RSS.
    """
    def __init__(self,c,s,budget):
        super().__init__(c,s,budget)
        self.owner=(os.getpid(),threading.get_ident())
        self.data_version=c.execute('PRAGMA data_version').fetchone()[0]
        self.peak_pending=0;self.transfers=0

    def check(self,c,budget):
        archive.require(self.owner==(os.getpid(),threading.get_ident()),'DIRECT_OWNER')
        super().check(c,budget)
        archive.require(c.execute('PRAGMA data_version').fetchone()[0]==self.data_version,'DIRECT_DATA_VERSION')

    def remember(self,c,s,row,public,budget):
        self.check(c,budget)
        archive.require(s['sha']==self.strategy_sha and row['id'] not in self.pending
                        and len(self.pending)<2 and type(public) is dict,'HANDOFF_SCOPE')
        # Only called immediately after _arguments fully validates segments.load.
        # No serialization/parse is performed here. Consumption still performs
        # ONE bounded canonical encoding, fully charged below, and no decoding.
        self.pending[row['id']]=(unique._history_identity(row),public)
        self.peak_pending=max(self.peak_pending,len(self.pending))

    def _public(self,c,row,data,*,budget=None):
        self.check(c,budget)
        item=self.pending.pop(row['id'],None)
        if item is None:return archive._public(c,row,data,budget=budget)
        from apps.api.shadow_runtime import strategy
        s=strategy(c,row['strategy_id'],hydrate=False)
        archive.require(s['sha']==self.strategy_sha and unique._history_identity(row)==item[0]
                        and segments.enabled(s),'HANDOFF_IDENTITY')
        manifest=record(c,s,row,budget);public=item[1]
        raw=segments.encode(public);budget.charge(len(raw))
        archive.require(digest(raw)==manifest['public_sha256']==data.get('result_ref',{}).get('public_sha256'),
                        'HANDOFF_SHA')
        value=unique._check_public(c,row,data,public,segmented=True,_archive=self,budget=budget)
        budget.charge();self.transfers+=1
        return value


@contextmanager
def installed():
    """Single-process test harness only, not safe for a multi-request server.

    There is no production routing/configuration flag for this prototype.
    """
    assert archive._ParentHandoff is OriginalHandoff
    archive._ParentHandoff=DirectHandoff
    try:yield
    finally:archive._ParentHandoff=OriginalHandoff
