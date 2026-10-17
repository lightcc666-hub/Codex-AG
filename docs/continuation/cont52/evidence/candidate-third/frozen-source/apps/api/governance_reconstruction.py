"""Offline verification of captured governance facts, never new approval.

The enclosing replay envelope must be anchored by an independently retained SHA.
Self-consistent snapshots alone cannot prove origin or absence of off-system trials.
"""
from __future__ import annotations
import json
from pathlib import Path
import sqlite3
from datetime import date
from .core import digest

SCHEMA = 'governance-reconstruction-v1'
FAMILIES = {'RULE_BASELINE', 'MODEL', 'PORTFOLIO', 'COMPARISON', 'WALKFORWARD', 'PERIOD_REPORT'}
MAX_ROWS = 10000
MAX_BYTES = 16 * 1024 * 1024
TERMINAL = {'SUCCEEDED', 'FAILED', 'INTERRUPTED', 'ABANDONED', 'SCREENED_OUT'}
JOB_STATUSES = {'QUEUED','RUNNING','SUCCEEDED','FAILED','CANCEL_REQUESTED','CANCELLED','BUDGET_BLOCKED'}
LIMITATIONS = ['EXTERNAL_ENVELOPE_SHA_REQUIRED_FOR_ORIGIN', 'UNREGISTERED_TRIAL_ABSENCE_NOT_PROVEN',
               'CURRENT_TASK_FACTS_ARE_NOT_HASH_CHAIN_HISTORY', 'NO_NEW_APPROVAL_OR_REAL_FORWARD_QUALIFICATION']


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _hashed(value):
    return {**value, 'sha256': digest(value)}


def _check_hash(value):
    require(isinstance(value, dict) and value.get('sha256') == digest({k:v for k,v in value.items() if k != 'sha256'}), 'HASH_MISMATCH')


def _chain(events, previous=None, owner=None):
    require(isinstance(events,list), 'CHAIN_TYPE')
    keys=set()
    for n,e in enumerate(events,1):
        _check_hash(e)
        require(type(e['sequence']) is int and e['sequence']==n and e['previous_sha256']==previous, 'CHAIN_SEQUENCE_OR_PREDECESSOR')
        if owner is not None:
            require(e['owner_id']==owner and e['idempotency_key'] not in keys, 'CHAIN_OWNER_OR_KEY')
            keys.add(e['idempotency_key'])
        previous=e['sha256']
    return previous


def _trial(protocol, events):
    if protocol is None:
        require(not events, 'EVENTS_WITHOUT_PROTOCOL')
        return {'status':'UNKNOWN','reason':'NO_REGISTERED_TRIAL_PROTOCOL','registered_attempt_count':None,
                'total_trial_count':None,'budget_remaining':None,'attempts':None}
    from .research_governance import GovernanceSpec
    _check_hash(protocol)
    spec=GovernanceSpec.model_validate(protocol['spec']).model_dump(mode='json')
    head=_chain(events,protocol['sha256'],protocol['owner_id'])
    attempts={};scopes=[]
    for e in events:
        r=e['request']
        if r['kind']=='REPORT_SCOPE':
            values=r['reported_candidate_ids'];require(isinstance(values,list) and all(isinstance(v,str) for v in values) and len(values)==len(set(values)), 'REPORT_SCOPE_INVALID')
            if set(values)!=set(spec['candidate_ids']):scopes.append(e)
            continue
        require(r['kind']=='ATTEMPT' and r['candidate_id'] in spec['candidate_ids'] and r['stage'] in {'SCREENING','DEVELOPMENT','FINAL'} and r['status'] in TERMINAL|{'REGISTERED','RUNNING'}, 'ATTEMPT_SCOPE')
        require(isinstance(r['attempt_id'],str) and bool(r['attempt_id'].strip()) and isinstance(r['details'],dict), 'ATTEMPT_FIELDS')
        old=attempts.get(r['attempt_id'])
        if old:
            require((r['candidate_id'],r['stage'])==(old['candidate_id'],old['stage']), 'ATTEMPT_IDENTITY')
            allowed=({'RUNNING'}|TERMINAL if old['status']=='REGISTERED' else TERMINAL if old['status']=='RUNNING' else set())
            require(r==old or r['status'] in allowed, 'ATTEMPT_TRANSITION')
        else:
            require(r['status']=='REGISTERED', 'ATTEMPT_REGISTRATION_REQUIRED')
            require(len(attempts)+spec['prior_screening_attempts']<spec['search_budget'], 'TRIAL_BUDGET_EXCEEDED')
        attempts[r['attempt_id']]=r
    return {'status':'VERIFIED_REGISTERED_FACTS','attempts':list(attempts.values()),
            'registered_attempt_count':len(attempts),'prior_screening_attempts':spec['prior_screening_attempts'],
            'total_trial_count':len(attempts)+spec['prior_screening_attempts'],
            'budget_remaining':spec['search_budget']-len(attempts)-spec['prior_screening_attempts'],
            'historical_scope_changes':scopes,'event_head_sha256':head}


def _object(obj, kind=None):
    require(isinstance(obj,dict) and obj['content_sha256']==digest(obj['content']), 'OBJECT_CONTENT')
    require(obj['id']=='pf_'+obj['kind']+'_'+obj['content_sha256'][:24] and (kind is None or obj['kind']==kind), 'OBJECT_IDENTITY')


def _object_chain(items,subject,key,kind,report_sha=None):
    head=None
    for n,o in enumerate(items,1):
        _object(o,kind);v=o['content']
        require(v[key]==subject and v['sequence']==n and v['previous_sha256']==head,'OBJECT_CHAIN_BINDING')
        if report_sha is not None:require(v['report_sha256']==report_sha and v['promotion_authorized'] is False,'MONTHLY_REVIEW_BINDING')
        head=o['content_sha256']
    return head


def _derive(s):
    require(s['schema_version']==SCHEMA,'SCHEMA')
    subject=s['subject'];family=subject['family'];identifier=subject['identifier'];scope=subject['scope']
    require(family in FAMILIES and isinstance(identifier,str) and identifier and scope in {'DEVELOPMENT','FULL'},'SUBJECT_SCOPE')
    require(scope!='FULL' or family=='WALKFORWARD','FULL_SCOPE')
    obj=s['subject_object']
    if family in {'WALKFORWARD','PERIOD_REPORT','COMPARISON','PORTFOLIO'}:
        _object(obj,{'WALKFORWARD':'wf_plan','PERIOD_REPORT':'research_period_report','COMPARISON':'comparison','PORTFOLIO':'target'}[family])
        require(obj['id']==identifier,'SUBJECT_OBJECT')
    else:
        _check_hash(obj);require(obj['id']==identifier and obj['family']==family and obj['facts']['id']==identifier,'SUBJECT_FACT')
        if family=='RULE_BASELINE':require(digest(obj['facts']['manifest'])==obj['facts']['manifest_hash'],'BASELINE_MANIFEST')
    access=s['access'];plan=subject['plan_id'];trial=s['trial'];facts=s['facts'];derived={}
    if family in {'WALKFORWARD','PERIOD_REPORT'}:
        require(plan==(identifier if family=='WALKFORWARD' else obj['content']['report_input']['plan_id']),'PLAN_BINDING')
        _object(s['plan_object'],'wf_plan');require(s['plan_object']['id']==plan,'PLAN_OBJECT')
        require(access['scope']=='GLOBAL_UNFILTERED_CHAIN_REGISTRATIONS_AND_LEGACY','ACCESS_SCOPE')
        head=_chain(access['events']);require(head==access['head_sha256'],'ACCESS_HEAD')
        regs=access['registrations'];legacy=access['legacy']
        require(len({r['id'] for r in regs})==len(regs) and len({r['id'] for r in legacy})==len(legacy),'REGISTRATION_DUPLICATE')
        reg=next((r for r in regs if r['id']==plan),None);require(reg is not None,'PLAN_REGISTRATION_MISSING')
        content=s['plan_object']['content'];config=content['config']
        require(reg['dataset_id']==config['dataset_id'],'REGISTRATION_DATASET')
        for record in regs:
            for field in ('start_date','development_end','holdout_start','holdout_end'):
                require(str(date.fromisoformat(record[field]))==record[field],'REGISTRATION_DATE')
            require(record['start_date']<=record['development_end']<record['holdout_start']<=record['holdout_end'],'REGISTRATION_RANGE')
            require(any(e['kind']=='PLAN_REGISTERED' and e['plan_id']==record['id'] and e['dataset_id']==record['dataset_id'] for e in access['events']),'REGISTRATION_ACCESS_LINK')
        for record in legacy:
            require(str(date.fromisoformat(record['start_date']))==record['start_date'] and str(date.fromisoformat(record['end_date']))==record['end_date'] and record['start_date']<=record['end_date'],'LEGACY_RANGE')
        require(reg['dataset_sha256']==content['input_hashes']['dataset_content'] and reg['development_end']==config['plan']['folds'][-1]['test']['end'] and reg['holdout_start']==config['plan']['final_holdout']['start'] and reg['holdout_end']==config['plan']['final_holdout']['end'],'REGISTRATION_MANIFEST')
        require(any(e['kind']=='PLAN_REGISTERED' and e['plan_id']==plan and e['details'].get('manifest_sha256')==s['plan_object']['content_sha256'] for e in access['events']),'REGISTERED_MANIFEST_SHA')
        overlap=lambda a,b:a<=reg['holdout_end'] and reg['holdout_start']<=b
        exposed=[e for e in access['events'] if e.get('start_date') and e.get('end_date') and overlap(e['start_date'],e['end_date'])]
        old=[r for r in legacy if overlap(r['start_date'],r['end_date'])]
        derived['access']={'event_head_sha256':head,'global_event_count':len(access['events']),
            'overlapping_final_reservations':sum(e['kind']=='FINAL_ACCESS_RESERVED' for e in exposed),
            'legacy_overlapping_reservations':len(old),'other_recorded_exposures':sum(e['kind'] in {'DATA_READ','LEGACY_MODEL_ACCESS_RESERVED','DEVELOPMENT_ACCESS_RESERVED'} for e in exposed),
            'fresh_unbiased_evidence':False}
        if trial['protocol'] is not None:require(trial['protocol']['owner_id']==plan,'PROTOCOL_OWNER')
        projected=_trial(trial['protocol'],trial['events']);derived['trial_accounting']=projected
        observed=trial['observed_summary']
        if trial['protocol'] is None:require(observed=={'status':'UNKNOWN','reason':'NO_REGISTERED_TRIAL_PROTOCOL'},'UNKNOWN_TRIAL_NOT_ZERO')
        else:
            for k in ('attempts','registered_attempt_count','prior_screening_attempts','total_trial_count','budget_remaining','historical_scope_changes','event_head_sha256'):
                require(observed[k]==projected[k],'TRIAL_SUMMARY_MISMATCH')
        phases=set()
        for r in facts['runs']:
            require(r['plan_id']==plan and r['phase'] in {'DEVELOPMENT','FINAL'} and r['phase'] not in phases,'RUN_SCOPE')
            phases.add(r['phase'])
        selection=facts['selection']
        if selection:
            _object(selection,'wf_selection');require(selection['content']['plan_id']==plan,'SELECTION_PLAN')
            require(any(e['kind']=='SELECTION_FROZEN' and e['plan_id']==plan and e['details'].get('selection_id')==selection['id'] and e['details'].get('selection_sha256')==selection['content_sha256'] for e in access['events']),'SELECTION_ACCESS_LINK')
        if 'FINAL' in phases or scope=='FULL':
            require(selection is not None and any(e['kind']=='FINAL_ACCESS_RESERVED' and e['plan_id']==plan for e in access['events']),'FINAL_RESERVATION_REQUIRED')
        if family=='PERIOD_REPORT':
            head=_object_chain(facts['bindings'],plan,'plan_id','research_report_binding')
            require(head==facts['binding_head_sha256'],'BINDING_HEAD')
            policies={o['id']:o for o in facts['policies']};require(len(policies)==len(facts['policies']),'POLICY_DUPLICATE')
            for o in policies.values():_object(o,'research_report_policy')
            require(set(policies)=={o['content']['policy_id'] for o in facts['bindings']},'POLICY_SET')
            src=obj['content']['source']
            require(any(o['content_sha256']==src['policy_head_sha256'] and o['content']['policy_id']==src['policy_id'] for o in facts['bindings']),'REPORT_POLICY_HEAD')
            require(policies[src['policy_id']]['content_sha256']==src['policy_sha256'],'REPORT_POLICY_HASH')
            mh=_object_chain(facts['monthly_reviews'],identifier,'report_id','research_monthly_review',obj['content_sha256'])
            require(mh==facts['monthly_head_sha256'],'MONTHLY_HEAD')
    else:
        require(plan is None and s['plan_object'] is None and access is None and trial is None,'UNSUPPORTED_GOVERNANCE_CLAIM')
        derived['trial_accounting']={'status':'UNKNOWN','reason':'NO_REGISTERED_TRIAL_PROTOCOL_CAPTURED_FOR_FAMILY','total_trial_count':None,'budget_remaining':None}
        if family=='COMPARISON':
            require(facts['registration']['id']==identifier,'COMPARISON_REGISTRATION')
            for n,r in enumerate(facts['runs'],1):
                require(r['comparison_id']==identifier and r['attempt_no']==n and r['run_kind'] in {'PRIMARY','REPRODUCE'},'COMPARISON_ATTEMPT_SEQUENCE')
                require((r['run_kind']=='REPRODUCE')==(r['prior_report_id'] is not None),'COMPARISON_REPRODUCTION_LINK')
    protocol=(obj['facts'].get('prediction_protocol') if family=='MODEL' else obj['content'].get('prediction_protocol') if family=='WALKFORWARD' else None)
    if protocol:
        from datetime import datetime
        require(digest({k:v for k,v in protocol.items() if k!='protocol_sha256'})==protocol['protocol_sha256'],'PREDICTION_PROTOCOL_HASH')
        require(protocol['semantics']=='PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND' and protocol['blind_status']=='NOT_ESTABLISHED','PREDICTION_PROTOCOL_AUTHORITY')
        config_hash=obj['facts']['config_hash'] if family=='MODEL' else digest(obj['content']['config'])
        require(protocol['configuration_sha256']==config_hash,'PREDICTION_PROTOCOL_CONFIG')
        created=obj['facts']['created_at'] if family=='MODEL' else obj['content']['created_at']
        require(datetime.fromisoformat(created)<=datetime.fromisoformat(protocol['frozen_at']),'PREDICTION_PROTOCOL_CREATION_ORDER')
    jobs=facts['jobs'];require(len({j['id'] for j in jobs})==len(jobs),'JOB_DUPLICATE')
    for j in jobs:
        require(j['status'] in JOB_STATUSES and isinstance(j['payload'],dict),'JOB_STATUS')
        key={'RULE_BASELINE':'experiment_id','MODEL':'experiment_id','PORTFOLIO':'target_id','COMPARISON':'comparison_id','WALKFORWARD':'plan_id','PERIOD_REPORT':'plan_id'}[family]
        require(j['payload'].get(key)==(plan or identifier),'JOB_SUBJECT')
        if protocol and (family=='MODEL' or j['payload'].get('phase')=='DEVELOPMENT'):
            require(j['payload'].get('prediction_protocol_sha256')==protocol['protocol_sha256'],'PREDICTION_PROTOCOL_JOB')
            require(datetime.fromisoformat(j['created_at'])>=datetime.fromisoformat(protocol['frozen_at']),'PREDICTION_PROTOCOL_BEFORE_JOB')
    for run in facts.get('runs',[]):require(run['job_id'] in {j['id'] for j in jobs},'MISSING_RUN_JOB')
    derived['job_facts']={'count':len(jobs),'states':{state:sum(j['status']==state for j in jobs) for state in sorted({j['status'] for j in jobs})},'history_kind':'CURRENT_SQL_FACT_PROJECTION_NOT_HASH_CHAIN'}
    return derived


def verify_governance(snapshot):
    """Pure offline check: no filesystem or database reads; no authorization effects."""
    base={'live_authorized':False,'promotion_authorized':False,'whole_governance_reconstructed':False,
          'limitations':LIMITATIONS,'checks':{},'derived':{}}
    try:
        require(len(json.dumps(snapshot,ensure_ascii=False,allow_nan=False).encode())<=MAX_BYTES,'BYTE_BUDGET')
        inventory=snapshot['inventory']
        require(inventory==_inventory(snapshot),'INVENTORY_MISMATCH')
        require(sum(v['rows'] for v in inventory.values())<=MAX_ROWS,'ROW_BUDGET')
        derived=_derive(snapshot)
        return {**base,'status':'VERIFIED','checks':{'captured_facts':'MATCH','inventory':'MATCH','scope':'MATCH'},'derived':derived}
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError) as exc:
        return {**base,'status':'REJECTED','checks':{'captured_facts':'FAILED'},'reason':str(exc)[:160]}


def _inventory(snapshot):
    sections={k:snapshot[k] for k in ('subject','subject_object','plan_object','access','trial','facts')}
    def rows(v):
        if isinstance(v,list):return len(v)+sum(rows(x) for x in v)
        if isinstance(v,dict):return sum(rows(x) for x in v.values())
        return 0
    return {k:{'sha256':digest(v),'rows':rows(v)} for k,v in sections.items()}


def export_governance(var,family,identifier,scope='DEVELOPMENT'):
    """Read-only capture; never invokes FINAL report routes or new access events."""
    require(family in FAMILIES and (scope=='DEVELOPMENT' or scope=='FULL' and family=='WALKFORWARD'),'SUBJECT_SCOPE')
    from . import portfolio_research  # registers the read-only publication owner resolver
    from . import artifact_publication as publications
    path=(Path(var)/'business.sqlite').resolve()
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as c:
        c.row_factory=sqlite3.Row;c.execute('BEGIN')
        def query(sql,args=()):
            values=[dict(r) for r in c.execute(sql+' LIMIT 10001',args)]
            require(len(values)<=MAX_ROWS,'ROW_BUDGET');return values
        def obj(i,kind):
            raw=query('SELECT * FROM portfolio_objects WHERE id=?',(i,));require(len(raw)==1 and raw[0]['kind']==kind,'OBJECT_NOT_FOUND')
            row=raw[0];ref=json.loads(row['data']);require(set(ref)=={'publication_ref'},'OBJECT_NOT_PUBLISHED')
            manifest=publications.verify_publication(var,ref['publication_ref'])
            require(manifest['owner_kind']=='portfolio_object' and manifest['owner_id']==i,'OBJECT_PUBLICATION_OWNER')
            path=Path(var)/manifest['path'];require(path.stat().st_size<=MAX_BYTES,'BYTE_BUDGET')
            value={'id':i,'kind':kind,'created_at':row['created_at'],'content_sha256':row['sha256'],'content':json.loads(path.read_text())}
            _object(value,kind);return value
        if family in {'WALKFORWARD','PERIOD_REPORT','COMPARISON','PORTFOLIO'}:
            subject=obj(identifier,{'WALKFORWARD':'wf_plan','PERIOD_REPORT':'research_period_report','COMPARISON':'comparison','PORTFOLIO':'target'}[family])
        else:
            table='experiments' if family=='RULE_BASELINE' else 'model_experiments'
            columns='id,status,created_at,manifest_hash,manifest' if family=='RULE_BASELINE' else 'id,status,created_at,config_hash,metadata'
            values=query('SELECT '+columns+' FROM '+table+' WHERE id=?',(identifier,));require(len(values)==1,'SUBJECT_NOT_FOUND')
            r=values[0]
            # Keep identity/status/config facts, never numerical result or model artifacts.
            content={k:r[k] for k in ('id','status','created_at','manifest_hash','config_hash') if k in r}
            if family=='RULE_BASELINE':content['manifest']=json.loads(r['manifest'])
            elif json.loads(r['metadata']).get('prediction_protocol'):
                model_metadata=json.loads(r['metadata'])
                content['prediction_protocol']=model_metadata['prediction_protocol']
                content['prediction_job_id']=model_metadata.get('job_id')
            subject=_hashed({'id':identifier,'family':family,'facts':content})
        plan=identifier if family=='WALKFORWARD' else subject['content']['report_input']['plan_id'] if family=='PERIOD_REPORT' else None
        s={'schema_version':SCHEMA,'subject':{'family':family,'identifier':identifier,'scope':scope,'plan_id':plan},'subject_object':subject,'plan_object':None,'access':None,'trial':None,'facts':{}}
        facts=s['facts']
        if plan:
            s['plan_object']=subject if family=='WALKFORWARD' else obj(plan,'wf_plan')
            regs=query('SELECT * FROM walkforward_registrations ORDER BY created_at,id')
            raw=query('SELECT * FROM research_access_events ORDER BY sequence');events=[]
            for r in raw:
                e=json.loads(r['payload']);require(e['sequence']==r['sequence'],'ACCESS_INDEX');events.append({**e,'sha256':r['sha256']})
            legacy=query('SELECT * FROM model_holdout_access ORDER BY accessed_at,id')
            s['access']={'scope':'GLOBAL_UNFILTERED_CHAIN_REGISTRATIONS_AND_LEGACY','registrations':regs,'events':events,'legacy':legacy,'head_sha256':events[-1]['sha256'] if events else None}
            from .research_governance import _read
            present=query('SELECT owner_id FROM research_governance_protocols WHERE owner_id=?',(plan,))
            if present:
                query('SELECT sequence FROM research_governance_events WHERE owner_id=?',(plan,))
                protocol,ev=_read(c,plan)
                # Same public summarize fields, projected from this one read-only
                # transaction rather than invoking summarize's write-capable context.
                attempts={e['request']['attempt_id']:e['request'] for e in ev if e['request']['kind']=='ATTEMPT'}
                prior=protocol['spec']['prior_screening_attempts'];candidates=set(protocol['spec']['candidate_ids'])
                summary={'attempts':list(attempts.values()),'registered_attempt_count':len(attempts),'prior_screening_attempts':prior,
                    'total_trial_count':len(attempts)+prior,'budget_remaining':protocol['spec']['search_budget']-len(attempts)-prior,
                    'historical_scope_changes':[e for e in ev if e['request']['kind']=='REPORT_SCOPE' and set(e['request']['reported_candidate_ids'])!=candidates],
                    'event_head_sha256':ev[-1]['sha256'] if ev else protocol['sha256']}
            else:protocol=None;ev=[];summary={'status':'UNKNOWN','reason':'NO_REGISTERED_TRIAL_PROTOCOL'}
            s['trial']={'protocol':protocol,'events':ev,'observed_summary':summary}
            facts['runs']=query('SELECT * FROM walkforward_runs WHERE plan_id=? ORDER BY requested_at,job_id',(plan,))
            sel=query('SELECT * FROM walkforward_selections WHERE plan_id=?',(plan,));facts['selection']=obj(sel[0]['selection_id'],'wf_selection') if sel else None
            if family=='PERIOD_REPORT':
                def subject_objects(kind,key,value):
                    raw=query('SELECT id FROM portfolio_objects WHERE kind=? ORDER BY created_at,id',(kind,))
                    found=[obj(r['id'],kind) for r in raw]
                    return sorted((o for o in found if o['content'][key]==value),key=lambda o:o['content']['sequence'])
                facts['bindings']=subject_objects('research_report_binding','plan_id',plan)
                facts['binding_head_sha256']=facts['bindings'][-1]['content_sha256'] if facts['bindings'] else None
                facts['policies']=[obj(i,'research_report_policy') for i in sorted({o['content']['policy_id'] for o in facts['bindings']})]
                facts['monthly_reviews']=subject_objects('research_monthly_review','report_id',identifier)
                facts['monthly_head_sha256']=facts['monthly_reviews'][-1]['content_sha256'] if facts['monthly_reviews'] else None
        elif family=='COMPARISON':
            regs=query('SELECT * FROM comparison_registrations WHERE id=?',(identifier,));require(len(regs)==1,'COMPARISON_REGISTRATION')
            facts['registration']=regs[0];facts['runs']=query('SELECT * FROM comparison_runs WHERE comparison_id=? ORDER BY attempt_no',(identifier,))
        # SQL projects factual job state, no results and no arbitrary error text.
        key={'RULE_BASELINE':'experiment_id','MODEL':'experiment_id','PORTFOLIO':'target_id','COMPARISON':'comparison_id','WALKFORWARD':'plan_id','PERIOD_REPORT':'plan_id'}[family]
        jobs=query('SELECT id,kind,status,created_at,payload FROM jobs WHERE json_extract(payload,?)=? ORDER BY created_at,id',('$.'+key,plan or identifier))
        facts['jobs']=[{**r,'payload':json.loads(r['payload'])} for r in jobs]
        s['inventory']=_inventory(s)
        checked=verify_governance(s)
        require(checked['status']=='VERIFIED','GOVERNANCE_CAPTURE_INVALID:'+str(checked.get('reason')))
        return s
