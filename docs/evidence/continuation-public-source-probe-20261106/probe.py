"""One request per source, no credentials, no asset fetching, no persistent config."""
import json,time
from pathlib import Path
from apps.api.connectors import ConnectorConfig,SearchInput,search_records,ConnectorError
from apps.api.core import now
root=Path('/workspace/cont54-runs/public-source-probe-20261106')
config=ConnectorConfig(remote_enabled=True,metadata_only=True,keys={},contact_email=None)
rows=[]
for source in ('arxiv','crossref','openalex','github'):
    started=now()
    try:
        result=search_records(SearchInput(source=source,query='portfolio',max_results=1,max_requests=1,max_attempts=1,max_seconds=12),config)
        row={k:result.get(k) for k in ('source','status','error','usage','request_evidence','evidence_mode','generated_at')}
        row['records']=[{'external_id':v['external_id'],'published_at':v['published_at'],'license':v['license'],
            'abstract_present':bool(v['abstract']),'source_record':v['source_record']} for v in result['items']]
    except ConnectorError as e:row={'source':source,'status':e.status,'error':{'code':e.code,'message':e.message}}
    row['started_at']=started;rows.append(row)
    (root/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(row,ensure_ascii=False),flush=True)
