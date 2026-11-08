"""Read-only reconstruction of THIS synthetic measurement fixture's inputs.

Requires a closed, WAL-free source and each previously recorded payload digest.
It does not recover arbitrary accounts, migrate data, or rerun market decisions.
"""
import argparse
import copy
import json
from pathlib import Path
import sqlite3
import time

import pyarrow.parquet as pq
from archive import Archive,Blocked,canonical,sha,require
from apps.api import shadow_runtime as runtime
from apps.api.core import digest


def run(source,output):
    source=source.resolve(strict=True);db=source/'runtime/business.sqlite'
    require(source.is_relative_to('/tmp'),'synthetic tmp source only')
    require(not Path(str(db)+'-wal').exists() and not Path(str(db)+'-shm').exists(),'source must be closed and checkpointed')
    checksum=sha(db.read_bytes());samples=[json.loads(x) for x in (source/'samples.jsonl').read_text().splitlines()]
    require(samples and all(x['http']==200 for x in samples),'completed reference trajectory only')
    require(output.parent.resolve().is_relative_to('/tmp') and not output.exists(),'new tmp output only')
    output.mkdir(mode=0o700);archive=Archive.create(output/'prototype.sqlite')
    c=sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True);c.row_factory=sqlite3.Row
    ids=[r[0] for r in c.execute('SELECT DISTINCT strategy_id FROM shadow_daily_runs')]
    require(len(ids)==1,'single known trajectory')
    s=runtime.strategy(c,ids[0]);a=runtime.account(c,s['account_id'])
    require(s['content']['synthetic'] is True and s['content']['account_mode']=='BACKFILL' and s['content']['config'].get('input_capture','NONE')=='NONE','reference synthetic NONE only')
    frozen,_=runtime._frozen_state(s,a)
    runs=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
    require(len(runs)==len(samples),'sample/run count')
    previous=None;accepted=[];batches=[];cache={};rows=[];tick=time.monotonic()
    for index,(row,sample) in enumerate(zip(runs,samples),1):
        data=json.loads(row['content']);day=row['trade_date']
        require(row['status']=='COMPLETED' and sample['session']==index and sample['date']==day and data['result']['effective_forward_days']==0,'completed synthetic sample')
        snapshot=data['snapshot_id']
        if snapshot not in cache:
            meta=json.loads(c.execute('SELECT metadata FROM datasets WHERE id=?',(snapshot,)).fetchone()[0])
            require(meta['synthetic'] is True and not any(meta.get(k) for k in ['excluded_ranges','normalization_lineage','paged_ingestion_lineage']),'simple synthetic snapshot only')
            p=(source/'runtime'/meta['path']).resolve(strict=True)
            require(p.is_relative_to(source/'runtime/datasets') and sha(p.read_bytes())==meta['sha256'],'snapshot bytes')
            values=pq.read_table(p).to_pylist()
            require(len(values)==meta['row_count'] and len({(x['date'],x['symbol']) for x in values})==len(values),'no revision selection approximation')
            for value in values:
                for field in ['open','high','low','close','limit_up_price','limit_down_price','amount_cny']:
                    if value.get(field) is not None:value[field]=str(value[field])
            cache[snapshot]=sorted(values,key=lambda x:(x['date'],x['symbol'],x['revision']))
        known={(r['date'],r['symbol']) for r in accepted}
        new=[r for r in cache[snapshot] if r['date']<=day and (r['date'],r['symbol']) not in known]
        payload={'frozen':frozen,'accepted_rows':accepted,'accepted_batches':batches,'new_rows':new,'session_date':day,'server_decision_at':data['started_at'],'mode':'BACKFILL','previous':previous}
        raw=canonical(payload)
        require(sha(raw)==sample['payload']['sha256'] and len(raw)==sample['payload']['bytes'],'exact original measurement digest required')
        require(runtime.shadow_inputs.reserved_hash(payload)==data['input_sha256'],'original reservation digest')
        result=data['result'];require(not result['deferred_rows'],'no deferred fixture approximation')
        scope={'owner':'synthetic-fixture-owner','account':row['account_id'],'strategy':row['strategy_id'],'run':row['id'],'fence':row['fence'],'operation':'advance'}
        archive.register(scope,sha(raw),digest(result));before=archive.stats()
        try:
            archive.publish(scope,raw,digest(result))
            require(archive.load(scope,sha(raw),digest(result))==raw,'persisted exact bytes')
            status='PERSISTED_EXACT'
        except Blocked as exc:
            require(archive.stats()==before,'rejected archive mutation');status='BLOCKED:'+str(exc)
        item={'session':index,'original_raw_bytes':len(raw),'original_payload_sha256':sha(raw),'status':status,**archive.stats()}
        rows.append(item)
        with (output/'samples.jsonl').open('a') as handle:handle.write(json.dumps(item)+'\n')
        accepted=sorted(accepted+new,key=lambda r:(r['date'],r['symbol']));batches=batches+[result['new_batch']]
        previous={**copy.deepcopy(result),'accepted_rows':copy.deepcopy(accepted),'accepted_batches':copy.deepcopy(batches)}
        require(digest({k:v for k,v in previous.items() if k!='state_sha256'})==previous['state_sha256'],'reconstructed historical state hash')
    c.close()
    require(sha(db.read_bytes())==checksum and not Path(str(db)+'-wal').exists() and not Path(str(db)+'-shm').exists(),'source unchanged')
    result={'prototype_only':True,'real_forward_days':0,'source':str(source),'source_db_sha256':checksum,'source_unchanged':True,'samples':len(rows),'persisted':sum(r['status']=='PERSISTED_EXACT' for r in rows),'blocked':[{k:r[k] for k in ['session','status','original_raw_bytes']} for r in rows if r['status']!='PERSISTED_EXACT'],'final':archive.stats(),'seconds':time.monotonic()-tick}
    (output/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();run(args.source,args.output)
