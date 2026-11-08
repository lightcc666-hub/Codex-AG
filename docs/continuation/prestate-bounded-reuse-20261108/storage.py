"""Private reference publication variant. Old production/reference files unchanged.

Only candidate self-decoding is removed. Persistent data and publication still
receive all account, hash, codec, length, ancestry, ledger and quota checks.
"""
def commit(b,c,manifest,frames,binding,storage,*,fault=lambda stage,c:None):
    w=b.w
    meter=b.Work();b.code_check();w.check_binding(binding);w.require(storage in b.MODES,'STORAGE_MODE')
    captured=[];wire=0
    for frame in frames:
        w.require(type(frame) is bytes and w.HEADER.size<len(frame)<=w.HEADER.size+w.PART_BYTES and len(captured)<w.MAX_PARTS,'FRAME_BUDGET')
        wire+=len(frame);w.require(wire<=w.MAX_WIRE_BYTES,'WIRE_BUDGET');captured.append(frame)
    raw,value=w.reconstruct(manifest,tuple(captured),binding)
    chunks,refs=b.prepare_chunks(binding['account_id'],raw) if storage=='CAS_ZLIB_128K' else ({},[])
    # Candidate bytes came from the full bounded canonical reconstruction;
    # retain fixed slices instead of decoding our own just-generated zlib again.
    # Every persisted block is still independently read, decoded and compared.
    candidates = {}
    if storage == 'CAS_ZLIB_128K':
        view = memoryview(raw)
        offset = 0
        for key, length in refs:
            part = view[offset:offset + length]
            w.require(length == min(b.BLOCK, len(raw) - offset) and w.sha(part) == key,
                      'CANDIDATE_SLICE')
            w.require(key not in candidates or candidates[key] == part, 'CANDIDATE_COLLISION')
            candidates[key] = part
            offset += length
        w.require(offset == len(raw) and set(candidates) == set(chunks), 'CANDIDATE_COVERAGE')
    def work():
        meter.take();b.old.policy(c,binding)
        task=c.execute('SELECT binding,storage,status FROM tasks WHERE run=?',(binding['run_id'],)).fetchone()
        w.require(task is not None and task[:2]==(w.old.encode(binding),storage),'TASK_BINDING')
        previous=b.history(c,binding['account_id'],meter)
        if task[2]=='COMMITTED':
            saved,_,r=b.load(c,binding,meter);w.require(saved==raw and r['manifest_sha256']==w.sha(manifest),'IDEMPOTENCY_CONFLICT');return r
        w.require(task[2]=='READY' and (previous['commit_sha256'] if previous else None)==binding['parent_commit_sha256'],'STALE_PARENT')
        ledger=b.old.ledger_rows(c,binding['account_id']);proposed=value['canonical_ledger']
        w.require(proposed[:len(ledger)]==ledger,'LEDGER_PREFIX')
        if previous:
            prior=w.old.decode(c.execute('SELECT binding FROM tasks WHERE run=?',(previous['run_id'],)).fetchone()[0])
            w.require(prior['trade_date']<binding['trade_date'] and prior['fence']<=binding['fence']
                and prior['frozen_sha256']==binding['frozen_sha256'],'PARENT_ORDER_OR_FROZEN')
        committed=b.receipt(binding,manifest,value,storage);head=b.old.result_head(binding,value,committed)
        run=binding['run_id'];account=binding['account_id'];new_chunks=[]
        for key,(meta,packed) in chunks.items():
            existing=c.execute('SELECT meta,packed FROM chunks WHERE account=? AND sha=?',(account,key)).fetchone()
            if existing:
                part = candidates[key]
                # One persisted reference/decoder, not two. Read/expanded
                # charges reflect the work actually done; final full stored
                # reconstruction below is unchanged and charged separately.
                meter.take(expanded=len(part),read=len(existing[0])+len(existing[1]),refs=1)
                w.require(b.unpack(account,key,*existing)==part,'CHUNK_CONFLICT')
            else:new_chunks.append((account,key,meta,packed))
        part_rows=[(run,i,frame) for i,frame in enumerate(captured)] if storage=='RAW_SEGMENTS' else []
        ref_rows=[(run,i,account,key,length) for i,(key,length) in enumerate(refs)]
        ledger_rows=[(account,i,event['event_id'],w.old.encode(event),run) for i,event in enumerate(proposed[len(ledger):],len(ledger))]
        addition=sum(b.row_bytes(row) for row in new_chunks+part_rows+ref_rows+ledger_rows)
        addition+=b.row_bytes((run,manifest,w.old.encode(committed)))+b.row_bytes((account,w.old.encode(head)))+len('COMMITTED')
        w.require(b.usage(c)['charged_bytes']+addition<=b.MAX_BYTES,'SHARED_QUOTA_RESERVATION')
        c.executemany('INSERT INTO chunks VALUES(?,?,?,?)',new_chunks);fault('after_chunks',c)
        c.executemany('INSERT INTO refs VALUES(?,?,?,?,?)',ref_rows);c.executemany('INSERT INTO parts VALUES(?,?,?)',part_rows);fault('after_refs',c)
        c.executemany('INSERT INTO ledger VALUES(?,?,?,?,?)',ledger_rows);fault('after_ledger',c)
        c.execute('INSERT INTO commits VALUES(?,?,?)',(run,manifest,w.old.encode(committed)))
        c.execute('INSERT INTO heads VALUES(?,?) ON CONFLICT(account) DO UPDATE SET body=excluded.body',(account,w.old.encode(head)))
        c.execute("UPDATE tasks SET status='COMMITTED' WHERE run=?",(run,));fault('after_head_receipt',c)
        saved,_,r=b.load(c,binding,meter);w.require(saved==raw and r==committed,'ATOMIC_RECONSTRUCTION')
        w.require(b.old.ledger_rows(c,account)==proposed,'ATOMIC_LEDGER')
        b.old.policy(c,binding);b.usage(c);fault('before_commit',c);b.old.policy(c,binding);return committed
    result=b.transaction(c,work,final_check=meter.take);fault('after_commit',c);return result

