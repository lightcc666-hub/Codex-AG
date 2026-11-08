"""Memory-only storage estimate, NOT a runtime codec or an admission mechanism.

Canonical input bytes are split into bounded, content-defined byte blocks. Each
recipe refers directly to bytes; there are no parent recipes or recursive refs.
This measures reconstruction and space only, NOT ownership, persistence, crash
recovery, rollback prevention, or a production FROZEN_V2 implementation.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from apps.api import shadow_inputs as inputs

FORMAT='MEASUREMENT_CDC_V1_NOT_RUNTIME'
MIN_BLOCK=1024
MAX_BLOCK=16384
MAX_REFS=2048
MAX_RECIPE=256*1024
ENVELOPE_RESERVE=4096 # proposed bound, not a measured NONE-mode envelope
GEAR=tuple(int.from_bytes(hashlib.sha256(b'ag-capacity-probe:'+bytes([i])).digest()[:8],'big') for i in range(256))


def sha(raw):return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def split(raw):
    start=0;rolling=0
    for end,value in enumerate(raw,1):
        rolling=((rolling<<1)+GEAR[value])&((1<<64)-1)
        size=end-start
        if size>=MIN_BLOCK and ((rolling&4095)==0 or size>=MAX_BLOCK):
            yield raw[start:end];start=end;rolling=0
    if start<len(raw):yield raw[start:]


def rebuild(recipe,blocks):
    if not isinstance(recipe,bytes) or len(recipe)>MAX_RECIPE:raise ValueError('recipe size')
    r=json.loads(recipe)
    if (type(r) is not dict or set(r)!={'format','raw_sha256','raw_bytes','blocks'}
            or r['format']!=FORMAT or canonical(r)!=recipe):raise ValueError('recipe format')
    if (type(r['raw_bytes']) is not int or not 0<r['raw_bytes']<=inputs.MAX_BYTES
            or type(r['blocks']) is not list or not 0<len(r['blocks'])<=MAX_REFS
            or type(r['raw_sha256']) is not str or not re.fullmatch('[0-9a-f]{64}',r['raw_sha256'])):
        raise ValueError('expanded bounds')
    total=0
    for ref in r['blocks']:
        if (type(ref) is not list or len(ref)!=2 or type(ref[0]) is not str
                or not re.fullmatch('[0-9a-f]{64}',ref[0]) or type(ref[1]) is not int
                or not 0<ref[1]<=MAX_BLOCK):raise ValueError('block reference')
        total+=ref[1]
        if total>inputs.MAX_BYTES:raise ValueError('expanded bounds')
    if total!=r['raw_bytes']:raise ValueError('expanded length')
    parts=[]
    for key,length in r['blocks']:
        part=blocks.get(key)
        if type(part) is not bytes or len(part)!=length or sha(part)!=key:raise ValueError('missing or changed block')
        parts.append(part)
    raw=b''.join(parts)
    if sha(raw)!=r['raw_sha256']:raise ValueError('raw identity')
    inputs.decode(raw) # retain canonical, size, node and depth limits
    return raw


class Probe:
    def __init__(self):
        self.blocks={};self.recipes=[];self.raw_bytes=0;self.chunk_bytes=0;self.recipe_bytes=0

    def observe(self,payload):
        raw=inputs.encode(payload)
        if len(self.recipes)>=inputs.MAX_BINDINGS:raise ValueError('binding budget')
        new={};refs=[]
        for part in split(raw):
            key=sha(part);refs.append([key,len(part)])
            if key in self.blocks:
                if self.blocks[key]!=part:raise ValueError('conflicting bytes')
            elif key in new:
                if new[key]!=part:raise ValueError('conflicting bytes')
            else:new[key]=part
        recipe=canonical({'format':FORMAT,'raw_sha256':sha(raw),'raw_bytes':len(raw),'blocks':refs})
        from collections import ChainMap
        if rebuild(recipe,ChainMap(new,self.blocks))!=raw:raise ValueError('reconstruction differs')
        added=sum(len(v)+64 for v in new.values()) # include each unique chunk's hex key
        total=self.chunk_bytes+added+self.recipe_bytes+len(recipe)+(len(self.recipes)+1)*ENVELOPE_RESERVE
        if total>inputs.MAX_STORED_BYTES:raise ValueError('proposed storage budget')
        self.blocks.update(new);self.recipes.append(recipe);self.raw_bytes+=len(raw)
        self.chunk_bytes+=added;self.recipe_bytes+=len(recipe)
        return {'status':'EXACT_BYTES_MEMORY_PROBE_ONLY','inputs':len(self.recipes),
            'raw_bytes_sum':self.raw_bytes,'unique_blocks':len(self.blocks),'chunk_bytes_with_keys':self.chunk_bytes,
            'recipe_bytes':self.recipe_bytes,'envelope_reserve_bytes':len(self.recipes)*ENVELOPE_RESERVE,
            'estimated_content_bytes_with_reserve':total,'latest_refs':len(refs),
            'production_enabled':False,'real_forward_days':0}


def self_test():
    p=Probe();value={'synthetic':True,'rows':[{'id':i,'value':'自制样例'+str(i)} for i in range(800)]}
    first=p.observe(value);second=p.observe(copy.deepcopy(value))
    assert first['unique_blocks']==second['unique_blocks']
    assert rebuild(p.recipes[0],p.blocks)==inputs.encode(value)
    r=json.loads(p.recipes[0]);assert len(r['blocks'])>1
    key=r['blocks'][0][0];checks=0
    def rejected(recipe,blocks):
        nonlocal checks
        try:rebuild(recipe,blocks)
        except (ValueError,inputs.HTTPException):checks+=1
        else:raise AssertionError('bad evidence accepted')
    missing={k:v for k,v in p.blocks.items() if k!=key};rejected(p.recipes[0],missing)
    changed={**p.blocks,key:b'x'+p.blocks[key][1:]};rejected(p.recipes[0],changed)
    for field,new in [('format','FROZEN_V1'),('raw_bytes',inputs.MAX_BYTES+1),('raw_sha256','0'*64),('blocks',r['blocks']*(MAX_REFS+1))]:
        altered={**r,field:new};rejected(canonical(altered),p.blocks)
    altered=copy.deepcopy(r);altered['blocks'][0][1]+=1;rejected(canonical(altered),p.blocks)
    altered=copy.deepcopy(r);altered['blocks'].reverse();rejected(canonical(altered),p.blocks)
    assert checks==8
    print(json.dumps({'reconstruction':True,'repeat_reuses_blocks':True,'negative_cases':checks,'runtime_enabled':False}))


def main():
    parser=argparse.ArgumentParser();group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--self-test',action='store_true');group.add_argument('--runtime',type=Path)
    args=parser.parse_args()
    if args.self_test:return self_test()
    db=args.runtime/'business.sqlite';c=sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)
    probe=Probe();summary=None
    for envelope,raw in c.execute('SELECT b.envelope,x.content FROM shadow_input_bindings_v1 b JOIN shadow_input_blobs_v1 x ON b.blob_sha=x.sha JOIN shadow_daily_runs r ON b.run_id=r.id ORDER BY r.trade_date,b.fence'):
        e=inputs.decode(envelope)
        if e['payload_sha256']!=sha(raw):raise ValueError('V1 stored identity')
        if len(envelope)>ENVELOPE_RESERVE:raise ValueError('envelope exceeds proposed reserve')
        summary=probe.observe(inputs.decode(raw))
    c.close();print(json.dumps(summary))


if __name__=='__main__':main()
