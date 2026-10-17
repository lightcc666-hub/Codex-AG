"""Frozen operating observations, with explicit cohorts, denominators and provenance.

These metrics do not certify strategy profitability, real-market evidence or humans.
"""
from __future__ import annotations
from contextlib import ExitStack
from datetime import datetime,timezone
from decimal import Decimal,localcontext
import json
from pathlib import Path
import sqlite3
from fastapi import APIRouter,Request,Response,HTTPException
from pydantic import BaseModel,ConfigDict,model_validator
from .core import database,db,digest,now,uid,storage_coordinator
from .library import CATALOG,actor,fail
from .artifact_publication import stage_json,bind_after_commit,owner_reference,register_owner,pending_guard,verify_publication

router=APIRouter()
VERSION='operational-created-cohort-v1'
LIMIT=10000
DEFINITIONS={
 'journey_completion':('P008','已登记关键旅程完成率','FRACTION','实际数据导入、固定比较、资料解析旅程；终态完成不表示策略有效'),
 'data_anomaly_locatability':('P008','数据异常可定位率','FRACTION','质量异常带原始行号或证券与日期位置；无异常样本不等于100%'),
 'experiment_reproducibility':('P008','实验同环境复现率','FRACTION','实际复现报告经济摘要相等；非干净安装认证'),
 'unexplained_accounting_differences':('P008','尚存账务差异项','DIFFERENCE_COUNT','每账户最新实际对账差异项；自由备注不视为已解释'),
 'failure_recovery':('P008','失败恢复结果','FRACTION','有租约过期事实且后续尝试成功；取消不等于恢复'),
 'research_evidence_completeness':('P008','已登记研究材料完整度','FRACTION','接入卡及固定证据可核验且当前可用；不是科学结论证明'),
 'traceable_items':('LIBRARY','条目来源可追溯率','FRACTION','存在保留来源记录与来源入口；手工元数据不是独立身份核验'),
 'version_conflicts':('LIBRARY','未裁决来源冲突','COUNT','原始冲突事实与已登记裁决分别保留'),
 'fulltext_availability':('LIBRARY','登记原件可得率','FRACTION','固定版本存在可校验原件且允许本地处理；README不等于论文全文'),
 'parse_quality':('LIBRARY','解析机械可读率','FRACTION','已发表解析含非空正文；不证明版面、公式或语义全部正确'),
 'translation_quality':('LIBRARY','译文机械审核可用率','FRACTION','固定版次通过机械检查和独立角色声明；不是真人语义黄金'),
 'source_failures':('LIBRARY','来源失败或部分失败','COUNT','各来源检索任务失败或PARTIAL；零命中不等于来源失败'),
 'acquisition_backlog':('LIBRARY','已登记补采积压','COUNT','未完成检索、下载、解析、翻译任务；未登记计划不推测'),
 'unit_document_cost':('LIBRARY','已登记文档任务单位成本','CNY_PER_DOCUMENT_TASK','绑定预算的文档任务实际成本；估算与待结算不视为零'),
 'effective_evidence':('LIBRARY','当前可核验原文证据数','COUNT','原件、引文、译文和来源门禁可核验；数量不是有效策略证明'),
 'candidate_waiting':('RESEARCH','候选待实验数','COUNT','接入卡没有已登记实验或采用引用；等待秒数随快照冻结'),
 'reproduction_differences':('RESEARCH','复现差异或失败次数','COUNT','实际复现尝试，不将原始运行成功当作复现成功'),
 'negative_results':('RESEARCH','已发表明确负结果','COUNT','比较评价明确FAIL；INCONCLUSIVE既不是成功也不是负面策略结论'),
 'a_share_migration':('RESEARCH','已登记迁移候选待核验条目','COUNT','存在实际接入卡及适配假设的条目计入待核验；实验结果另列，不计为迁移已完成'),
 'independent_evaluation':('RESEARCH','独立账本评价可核验率','FRACTION','已发表比较各分支的确定性独立评价；非独立自然人认证'),
 'adoption_decisions':('RESEARCH','研究采用决定','COUNT','当前有效研究批准；拒绝、待审、失效均保留，不授权影子或实盘'),
 'task_recovery':('ENGINEERING','任务恢复结果','FRACTION','实际租约恢复事件；工程运行不代表真实市场输入'),
 'severe_defects':('ENGINEERING','登记未关闭严重缺陷','COUNT','显式角色定级及恢复证据；不自动将测试失败定为严重缺陷'),
 'backup_drills':('ENGINEERING','实际备份恢复演练率','FRACTION','隔离恢复演练记录；备份创建不等于恢复成功'),
 'interface_compatibility':('ENGINEERING','已核验接口兼容用例率','FRACTION','明确ENGINEERING_TEST范围，不能作为业务旅程成功'),
 'budgets':('ENGINEERING','登记预算占用','CNY','当前已用加预留；与实际费用、收益分开'),
}


def stamp(value):
    if not isinstance(value,str):raise ValueError('missing timestamp')
    parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None:raise ValueError('timezone required')
    return parsed.astimezone(timezone.utc)


class ReportInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    window_start:str
    window_end:str
    @model_validator(mode='after')
    def valid(self):
        if stamp(self.window_start)>=stamp(self.window_end):raise ValueError('start must precede end')
        return self


def owner(var,record):
    with sqlite3.connect((Path(var).resolve()/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        row=c.execute('SELECT data FROM operational_metrics_reports WHERE id=?',(record['owner_id'],)).fetchone()
    return 'COMMITTED' if row and owner_reference(json.loads(row[0])).get('publication_id')==record['id'] else 'ORPHAN'
register_owner('operational_metrics_report',owner)


def init_db(var):
    with database(var) as c:
        c.execute('CREATE TABLE IF NOT EXISTS operational_metrics_reports(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,data TEXT NOT NULL)')
        c.execute("CREATE TRIGGER IF NOT EXISTS operational_metrics_reports_delete BEFORE DELETE ON operational_metrics_reports BEGIN SELECT RAISE(ABORT,'metrics snapshot immutable'); END")
        c.execute("""CREATE TRIGGER IF NOT EXISTS operational_metrics_reports_update BEFORE UPDATE ON operational_metrics_reports
        WHEN NOT COALESCE((OLD.id=NEW.id AND OLD.created_at=NEW.created_at
        AND json_extract(OLD.data,'$.publication_intent') IS NOT NULL AND json_extract(OLD.data,'$.publication_ref') IS NULL
        AND json_extract(NEW.data,'$.publication_intent') IS NULL
        AND json_extract(OLD.data,'$.publication_intent')=json_extract(NEW.data,'$.publication_ref.publication_id')
        AND json_remove(OLD.data,'$.publication_intent')=json_remove(NEW.data,'$.publication_ref')),0)
        BEGIN SELECT RAISE(ABORT,'metrics snapshot immutable'); END""")


def read_rows(c,table):
    rows=[dict(r) for r in c.execute('SELECT * FROM '+table+' ORDER BY rowid LIMIT ?',(LIMIT+1,))]
    if len(rows)>LIMIT:fail('METRICS_SCAN_BUDGET','指标来源超过10000对象，未发布截断报告',422)
    return rows


def error_code(exc):
    if isinstance(exc,HTTPException) and isinstance(exc.detail,dict):return exc.detail.get('code','SOURCE_VALIDATION_FAILED')
    return type(exc).__name__


class Collector:
    def __init__(self,body,observed_at):
        self.start=stamp(body.window_start);self.end=stamp(body.window_end);self.observed=stamp(observed_at)
        self.objects={};self.inventory=[];self.cache={};self.missing={}
    def rows(self,c,table,name):
        key=name+':'+table
        if key in self.cache:return self.cache[key]
        invalid=[]
        try:
            rows=read_rows(c,table);availability='AVAILABLE';error=None
            for row in rows:
                for column in ('data','details','metadata','payload','result','differences','expected','actual'):
                    if row.get(column) is None:continue
                    try:
                        parsed=json.loads(row[column])
                        if not isinstance(parsed,list if column=='differences' else dict):raise ValueError('unexpected source shape')
                    except (TypeError,ValueError):
                        invalid.append(str(row.get('id',row.get('job_id',row.get('category','UNKNOWN')))))
            if invalid:availability='UNAVAILABLE';error='SOURCE_ROW_INVALID_JSON'
        except sqlite3.Error:
            rows=[];availability='UNAVAILABLE';error='SOURCE_TABLE_UNAVAILABLE'
        self.inventory.append({'source':key,'rows':len(rows),'sha256':digest(rows),'availability':availability,'error_code':error,'invalid_row_ids':sorted(set(invalid))})
        self.cache[key]=rows if availability=='AVAILABLE' else []
        return self.cache[key]
    def unavailable(self,metrics,reason):
        for metric in metrics:self.missing[metric]=reason
    def add(self,metric,kind,identifier,created,outcome,raw,*,facts=None,reason=None,provenance='UNKNOWN',api_path=None,current_snapshot=False):
        if outcome not in {'SUCCESS','FAILURE','EXCLUDED','UNKNOWN'}:raise ValueError('invalid outcome')
        reasons=[reason] if reason else []
        try:
            time=stamp(created)
            if not current_snapshot and not self.start<=time<self.end:
                outcome='EXCLUDED';reasons.append('OUTSIDE_CREATED_COHORT')
            if time>self.observed:outcome='EXCLUDED';reasons.append('FUTURE_EVENT')
        except (ValueError,TypeError):outcome='EXCLUDED';reasons.append('MISSING_EVENT_TIME')
        key=digest({'metric':metric,'kind':kind,'id':identifier})
        self.objects[key]={'key':key,'metric_id':metric,'kind':kind,'id':identifier,'created_at':created,
            'classification':outcome,'reason_codes':reasons,'source_sha256':digest(raw),'api_path':api_path,
            'facts':facts or {},'provenance':provenance}
    def metrics(self):
        result=[]
        for identifier,(category,label,unit,definition) in DEFINITIONS.items():
            objects=[v for v in self.objects.values() if v['metric_id']==identifier]
            def summary(values):
                success=[v for v in values if v['classification']=='SUCCESS'];failure=[v for v in values if v['classification']=='FAILURE']
                excluded=[v for v in values if v['classification'] in {'EXCLUDED','UNKNOWN'}]
                denominator=len(success)+len(failure);value=None
                if denominator:
                    if unit=='FRACTION':
                        with localcontext() as ctx:ctx.prec=28;value=str(Decimal(len(success))/denominator)
                    elif unit=='DIFFERENCE_COUNT':value=str(sum(v['facts'].get('difference_count',0) for v in success+failure))
                    elif unit=='CNY':value=str(sum((Decimal(v['facts']['occupied_cny']) for v in success+failure),Decimal(0)))
                    elif unit=='CNY_PER_DOCUMENT_TASK':
                        if not any(v['facts'].get('actual_cost_unknown') and 'OUTSIDE_CREATED_COHORT' not in v['reason_codes'] and 'FUTURE_EVENT' not in v['reason_codes'] for v in values):value=str(sum((Decimal(v['facts']['actual_cny']) for v in success),Decimal(0))/denominator)
                    else:value=str(len(success))
                return {'value':value,'numerator':len(success),'denominator':denominator,'excluded':len(excluded)}
            computed=summary(objects)
            reason=self.missing.get(identifier)
            if reason:computed['value']=None
            status='AVAILABLE' if computed['value'] is not None else 'NOT_INSTRUMENTED' if reason and reason.startswith('NOT_INSTRUMENTED') else 'INSUFFICIENT_EVIDENCE'
            result.append({'id':identifier,'label':label,'category':category,'unit':unit,'status':status,**computed,
                'definition':definition,'classification_semantics':'OBSERVED_OUTCOME' if unit=='FRACTION' else 'PREDICATE_MEMBERSHIP_NOT_SUCCESS','aggregate_scope':'ALL_OBSERVED_PROVENANCE_NOT_REAL_WORLD_SUCCESS_RATE','source_availability':'UNAVAILABLE' if reason and not reason.startswith('NOT_INSTRUMENTED') else 'NOT_INSTRUMENTED' if reason else 'AVAILABLE','denominator_scope':'CREATED_COHORT_CURRENT_OBSERVED_STATE; SUCCESS+FAILURE; EXCLUDED/UNKNOWN_RETAINED',
                'missing_reason':reason or ('NO_APPLICABLE_OBSERVATIONS_OR_UNKNOWN_ACTUAL_COST' if computed['value'] is None else None),
                'required_next_evidence':None if computed['value'] is not None else '生成对应真实业务对象或补齐缺失的权威观察；测试计数不能替代',
                'success_object_keys':[v['key'] for v in objects if v['classification']=='SUCCESS'],
                'failure_object_keys':[v['key'] for v in objects if v['classification']=='FAILURE'],
                'excluded_object_keys':[v['key'] for v in objects if v['classification'] in {'EXCLUDED','UNKNOWN'}],
                'distribution':{state:sum(v['facts'].get('state')==state for v in objects) for state in sorted({v['facts'].get('state') for v in objects if isinstance(v['facts'].get('state'),str)})},
                'provenance_breakdown':{p:summary([v for v in objects if v['provenance']==p]) for p in sorted({v['provenance'] for v in objects})}})
        return result


def collect_report(var,project_root,body):
    from . import document_jobs as docs,library_governance as governance,library_lineage as lineage,library_translations as translations
    from .data import get_dataset_manifest
    from .portfolio_research import read_object
    observed_at=now();result=Collector(body,observed_at)
    if result.end>result.observed:fail('METRICS_FUTURE_WINDOW','统计窗口结束不能晚于当前服务器时间',422)
    capture_started=now()
    # Acquire real SQLite writer guards in a fixed order. Canonical adapters reuse
    # these active transactions; no network/model work occurs inside this snapshot.
    with storage_coordinator(var),ExitStack() as stack:
        connections={name:stack.enter_context(database(var,name)) for name in sorted(('business.sqlite',CATALOG,'ledger_shadow.sqlite'))}
        business=connections['business.sqlite'];catalog=connections[CATALOG];ledger=connections['ledger_shadow.sqlite']
        datasets={r['id']:r for r in result.rows(business,'datasets','business')}
        def dataset_provenance(identifier):
            row=datasets.get(identifier)
            return 'SYNTHETIC' if row and row['synthetic'] else 'NON_SYNTHETIC_RECORDED' if row else 'UNKNOWN'
        jobs={r['id']:r for r in result.rows(business,'jobs','business')}
        events=result.rows(business,'job_events','business')
        ingestion=result.rows(business,'data_ingestion_runs','business')
        for run in ingestion:
            details=json.loads(run['details']);quality=details.get('quality_report',details)
            facts={'state':run['status'],'journey':'DATA_INGESTION'};provenance=dataset_provenance(run['dataset_id'])
            invalid=None
            if run['status']=='COMPLETED':
                try:get_dataset_manifest(var,run['dataset_id'],allow_withdrawn=True)
                except (HTTPException,ValueError,OSError) as exc:invalid=error_code(exc)
            outcome='SUCCESS' if run['status']=='COMPLETED' else 'FAILURE' if run['status'] in {'FAILED','REJECTED'} else 'EXCLUDED'
            if invalid:outcome='FAILURE'
            result.add('journey_completion','data_ingestion',run['id'],run['started_at'],outcome,run,facts=facts,reason=invalid,provenance=provenance,api_path='/api/v1/data/ingestion-runs')
            for index,issue in enumerate(quality.get('issues',[])):
                located=isinstance(issue.get('row'),int) or bool(issue.get('symbol') and issue.get('date'))
                result.add('data_anomaly_locatability','data_issue',run['id']+':'+str(index),run['started_at'],'SUCCESS' if located else 'FAILURE',issue,
                    facts={'run_id':run['id'],'code':issue.get('code'),'row':issue.get('row'),'symbol':issue.get('symbol'),'date':issue.get('date')},provenance=provenance,api_path='/api/v1/data/ingestion-runs')
        attempts=result.rows(business,'comparison_runs','business');reports={r['job_id']:r for r in result.rows(business,'comparison_reports','business')}
        for attempt in attempts:
            job=jobs.get(attempt['job_id']);state=job['status'] if job else 'MISSING_JOB';report=None;reason=None;provenance='UNKNOWN'
            try:
                manifest=read_object(var,attempt['comparison_id'],'comparison')['content']
                target=manifest.get('target_bindings',{})
                # The actual fixed comparison currently uses synthetic research inputs;
                # infer provenance only from registered target dataset, never its success.
                dataset_id=target.get('dataset_id') if isinstance(target,dict) else None
                provenance=dataset_provenance(dataset_id)
                if attempt['job_id'] in reports:report=read_object(var,reports[attempt['job_id']]['report_id'],'comparison_report')['content']
            except (HTTPException,ValueError,KeyError) as exc:reason=error_code(exc)
            outcome='SUCCESS' if state=='SUCCEEDED' and report and not reason else 'FAILURE' if state in {'FAILED','CANCELLED'} or reason else 'EXCLUDED'
            facts={'state':state,'journey':'FIXED_COMPARISON','comparison_id':attempt['comparison_id'],'run_kind':attempt['run_kind'],'attempt_no':attempt['attempt_no']}
            path='/api/v1/jobs/'+attempt['job_id']
            result.add('journey_completion','comparison_attempt',attempt['job_id'],attempt['created_at'],outcome,attempt,facts=facts,reason=reason,provenance=provenance,api_path=path)
            reproduction=(report or {}).get('reproducibility',{})
            is_reproduction=bool(attempt.get('prior_report_id'))
            reproduced=is_reproduction and reproduction.get('status')=='EXACT_SAME_ENVIRONMENT' and reproduction.get('prior_economic_sha256')==reproduction.get('current_economic_sha256') and bool(reproduction.get('prior_economic_sha256'))
            replay_outcome='SUCCESS' if reproduced and outcome=='SUCCESS' else 'FAILURE' if is_reproduction and outcome=='FAILURE' or is_reproduction and report and not reproduced else 'EXCLUDED'
            replayfacts={**facts,'reproduction_status':reproduction.get('status','NOT_REQUESTED'),'prior_economic_sha256':reproduction.get('prior_economic_sha256'),'current_economic_sha256':reproduction.get('current_economic_sha256')}
            result.add('experiment_reproducibility','comparison_attempt',attempt['job_id'],attempt['created_at'],replay_outcome,attempt,facts=replayfacts,reason=reason or ('NOT_REQUESTED_OR_PENDING' if replay_outcome=='EXCLUDED' else None),provenance=provenance,api_path=path)
            result.add('reproduction_differences','comparison_attempt',attempt['job_id'],attempt['created_at'],'SUCCESS' if replay_outcome=='FAILURE' else 'FAILURE' if replay_outcome=='SUCCESS' else 'EXCLUDED',attempt,facts=replayfacts,provenance=provenance,api_path=path)
            decision=(report or {}).get('comparison',{}).get('decision')
            result.add('negative_results','comparison_attempt',attempt['job_id'],attempt['created_at'],'SUCCESS' if decision=='FAIL' else 'EXCLUDED' if decision in (None,'INCONCLUSIVE') else 'FAILURE',attempt,
                facts={**facts,'decision':decision},reason='JOB_FAILURE_IS_NOT_NEGATIVE_STRATEGY_RESULT' if not report else None,provenance=provenance,api_path=path)
            arms=(report or {}).get('arms',[])
            exact=bool(arms) and all(a.get('status')=='COMPLETED' and a.get('metrics',{}).get('evaluation',{}).get('status')=='EXACT' for a in arms)
            result.add('independent_evaluation','comparison_attempt',attempt['job_id'],attempt['created_at'],'SUCCESS' if exact else 'FAILURE' if report else 'EXCLUDED',attempt,
                facts={**facts,'all_arms_exact':exact,'natural_person_independence_verified':False},provenance=provenance,api_path=path)
        recons=result.rows(ledger,'reconciliations','ledger_shadow');latest={}
        for row in sorted(recons,key=lambda r:(r['created_at'],r['id'])):latest[row['account_id']]=row['id']
        for row in recons:
            differences=json.loads(row['differences']);outcome='SUCCESS' if differences else 'FAILURE'
            if latest[row['account_id']]!=row['id']:outcome='EXCLUDED'
            result.add('unexplained_accounting_differences','reconciliation',row['id'],row['created_at'],outcome,row,
                facts={'state':row['status'],'account_id':row['account_id'],'difference_count':len(differences),'is_latest_for_account':latest[row['account_id']]==row['id']},
                reason='SUPERSEDED_RECONCILIATION' if outcome=='EXCLUDED' else None,provenance='OPERATIONAL',api_path='/api/v1/accounts/'+row['account_id']+'/reconciliations')
        for job in jobs.values():
            expired=[e for e in events if e['job_id']==job['id'] and e['event']=='LEASE_EXPIRED']
            outcome='SUCCESS' if expired and job['status']=='SUCCEEDED' and job['attempt']>1 else 'FAILURE' if expired and job['status'] in {'FAILED','CANCELLED'} else 'EXCLUDED'
            facts={'state':job['status'],'attempts':job['attempt'],'lease_expired_events':len(expired),'kind':job['kind']}
            for metric in ('failure_recovery','task_recovery'):
                result.add(metric,'job',job['id'],job['created_at'],outcome,job,facts=facts,reason='NO_RECOVERY_EVENT_OR_PENDING' if outcome=='EXCLUDED' else None,provenance='OPERATIONAL',api_path='/api/v1/jobs/'+job['id']+'/events')
            if job['kind'] in {'literature_search','document_parse','document_translate','document_download'}:
                pending=job['status']!='SUCCEEDED'
                result.add('acquisition_backlog','job',job['id'],job['created_at'],'SUCCESS' if pending else 'FAILURE',job,facts=facts,provenance='UNKNOWN',api_path='/api/v1/jobs/'+job['id'])
            if job['kind']=='literature_search':
                from .jobs import decode
                try:
                    output=decode(job,var).get('result') or {};bad=job['status']=='FAILED' or output.get('status')=='PARTIAL'
                    mode=output.get('evidence_mode','UNKNOWN');provenance='SYNTHETIC' if mode=='SYNTHETIC_FIXTURE' else 'UNKNOWN'
                    result.add('source_failures','job',job['id'],job['created_at'],'SUCCESS' if bad else 'FAILURE' if job['status']=='SUCCEEDED' else 'EXCLUDED',job,
                        facts={**facts,'source_status':output.get('status'),'next_cursor_present':bool(output.get('next_cursor'))},provenance=provenance,api_path='/api/v1/jobs/'+job['id'])
                except HTTPException as exc:result.add('source_failures','job',job['id'],job['created_at'],'SUCCESS',job,reason=error_code(exc),api_path='/api/v1/jobs/'+job['id'])
        for row in result.rows(business,'library_retrieval_runs','business'):
            retrieval=json.loads(row['data'])
            for index,child in enumerate(retrieval.get('searches',[])):
                # Children with jobs are already counted above. Configuration/rights
                # refusal can precede job creation and must remain observable.
                if child.get('job_id'):continue
                state=child.get('status','UNKNOWN');code=(child.get('error') or {}).get('code')
                outcome='SUCCESS' if state=='BLOCKED' else 'EXCLUDED'
                for metric in ('source_failures','acquisition_backlog'):
                    result.add(metric,'retrieval_source',retrieval['id']+':'+str(index),retrieval.get('created_at'),'EXCLUDED' if metric=='source_failures' else outcome,child,
                        facts={'state':state,'source':child.get('source'),'retrieval_run_id':retrieval['id'],'job_created':False},
                        reason=code or 'NO_CHILD_JOB',provenance='OPERATIONAL',api_path='/api/v1/retrieval-runs/'+retrieval['id'])
        _library(result,var,catalog,business,jobs,docs,governance,lineage,translations)
        _engineering(result,var,project_root,business)
        dependencies={
            'business:datasets':['journey_completion','data_anomaly_locatability','experiment_reproducibility','negative_results','independent_evaluation'],
            'business:data_ingestion_runs':['journey_completion','data_anomaly_locatability'],
            'business:jobs':['journey_completion','experiment_reproducibility','reproduction_differences','failure_recovery','task_recovery','source_failures','acquisition_backlog','parse_quality','unit_document_cost'],
            'business:job_events':['failure_recovery','task_recovery'],
            'business:library_retrieval_runs':['source_failures','acquisition_backlog'],
            'business:comparison_runs':['journey_completion','experiment_reproducibility','reproduction_differences','negative_results','independent_evaluation'],
            'business:comparison_reports':['journey_completion','experiment_reproducibility','reproduction_differences','negative_results','independent_evaluation'],
            'ledger_shadow:reconciliations':['unexplained_accounting_differences'],
            'catalog:research_item':['traceable_items','a_share_migration','effective_evidence','research_evidence_completeness','adoption_decisions'],
            'catalog:source_record':['traceable_items','version_conflicts'],
            'catalog:research_version':['fulltext_availability','effective_evidence','research_evidence_completeness'],
            'catalog:document_asset':['fulltext_availability'],
            'catalog:document_task':['parse_quality','journey_completion','unit_document_cost','acquisition_backlog'],
            'catalog:document_parse':['parse_quality','journey_completion'],
            'catalog:library_translation_editions':['translation_quality','effective_evidence','research_evidence_completeness'],
            'catalog:evidence':['effective_evidence','research_evidence_completeness'],
            'catalog:library_integration_cards':['candidate_waiting','research_evidence_completeness','a_share_migration'],
            'catalog:library_experiment_links':['candidate_waiting','a_share_migration'],
            'catalog:library_adoptions':['candidate_waiting','adoption_decisions'],
            'catalog:library_field_decisions':['version_conflicts'],'catalog:library_search_imports':['version_conflicts'],
            'business:budget_reservations':['unit_document_cost'],'business:budgets':['budgets']}
        for source in result.inventory:
            if source['availability']!='AVAILABLE':
                affected=dependencies.get(source['source'],[])
                result.unavailable(affected,'SOURCE_UNAVAILABLE:'+source['source'])
                for metric in affected:
                    result.add(metric,'unavailable_source',source['source'],observed_at,'UNKNOWN',source,
                        facts={'state':'UNAVAILABLE','invalid_row_ids':source.get('invalid_row_ids',[]),'source':source['source']},reason=source['error_code'],provenance='OPERATIONAL',current_snapshot=True)
        capture_finished=now()
    metrics=result.metrics()
    return {'id':uid('omr'),'created_at':now(),'observed_at':observed_at,'window':{'start':body.window_start,'end':body.window_end,'basis':'CREATED_COHORT_CURRENT_STATE'},
        'definition_version':VERSION,'source_inventory':result.inventory,'metrics':metrics,'objects':result.objects,
        'capture':{'started_at':capture_started,'finished_at':capture_finished,'consistency':'COORDINATED_SQLITE_WRITER_GUARDS; ENGINEERING_FILES_CAPTURED_WITH_HASH'},
        'limitations':['INSTRUMENTED_JOURNEYS_ONLY_NOT_ALL_PRODUCT_JOURNEYS','NO_PROFITABILITY_OR_LIVE_ACCEPTANCE','CURRENT_STATE_OF_CREATED_COHORT_NOT_HISTORICAL_AS_OF',
            'SAME_ENVIRONMENT_REPLAY_NOT_CLEAN_INSTALL','ROLE_ATTESTATION_NOT_HUMAN_SEMANTIC_GOLDEN','UNKNOWN_PROVENANCE_NOT_REAL_DATA'], 'live_permission':False}


def _library(result,var,c,business,jobs,docs,governance,lineage,translations):
    from .library import _get,verify_asset
    raw_items=result.rows(c,'research_item','catalog');source_rows=result.rows(c,'source_record','catalog')
    versions=result.rows(c,'research_version','catalog');asset_rows=result.rows(c,'document_asset','catalog')
    evidence_rows=result.rows(c,'evidence','catalog');cards=result.rows(c,'library_integration_cards','catalog')
    links=result.rows(c,'library_experiment_links','catalog');adoptions=result.rows(c,'library_adoptions','catalog')
    field_decisions=result.rows(c,'library_field_decisions','catalog')
    for row in raw_items:
        value=json.loads(row['data']);sources=[s for s in source_rows if s['item_id']==row['id']]
        traceable=bool(sources) and all(json.loads(s['data']).get('source_url') for s in sources)
        modes={json.loads(s['data']).get('connector_provenance',{}).get('evidence_mode') for s in sources}
        provenance='SYNTHETIC' if modes=={'SYNTHETIC_FIXTURE'} else 'UNKNOWN'
        result.add('traceable_items','research_item',row['id'],row['created_at'],'SUCCESS' if traceable else 'FAILURE',row,
            facts={'source_record_ids':[s['id'] for s in sources],'verification':'RETAINED_METADATA_PROVENANCE_NOT_REAL_IDENTITY_CERTIFICATION'},provenance=provenance,api_path='/api/v1/research-items/'+row['id'])
        item_cards=[card['id'] for card in cards if card['item_id']==row['id']]
        card_facts=[]
        for card_id in item_cards:
            try:
                card=governance._card(c,var,card_id)
                card_facts.append({'card_id':card_id,'target_module':card['target_module'],
                    'adaptation_hypothesis_sha256':digest(card['adaptation_hypotheses']),
                    'original_method_sha256':digest(card['original_method']),'content_sha256':card['content_sha256']})
            except (HTTPException,ValueError,KeyError,OSError):pass
        item_links=[link for link in links if link['item_id']==row['id']]
        comparison_ids=[];link_errors=[];comparison_facts=[]
        for link in item_links:
            try:
                registered=lineage._read(c,'library_experiment_links',link['id'])
                lineage.verify_experiment_link(c,var,registered)
                comparison_ids.append(registered['comparison_id'])
                from .comparison_research import _report
                outcome={'comparison_id':registered['comparison_id'],'manifest_sha256':registered['comparison_manifest_sha256'],
                    'config_sha256':digest(registered['comparison_config']),'state':'NOT_RUN','decision':None}
                try:
                    published=_report(var,registered['comparison_id'])
                    outcome.update(state=published['content']['status'],decision=published['content']['comparison']['decision'],
                        report_id=published['id'],report_sha256=published['content_sha256'])
                except HTTPException as exc:
                    if not isinstance(exc.detail,dict) or exc.detail.get('code')!='COMPARISON_REPORT_NOT_READY':raise
                comparison_facts.append(outcome)
            except (HTTPException,ValueError,KeyError,OSError) as exc:link_errors.append(error_code(exc))
        result.add('a_share_migration','research_item',row['id'],row['created_at'],'SUCCESS' if card_facts else 'EXCLUDED',row,
            facts={'state':'PENDING_VERIFICATION_WITH_REGISTERED_EXPERIMENT' if comparison_ids else 'PENDING_VERIFICATION',
                'declared_status':value.get('a_share_migration_status','UNVERIFIED'),'verification':'DECLARED_LABEL_NOT_ACCEPTANCE',
                'integration_card_ids':item_cards,'registered_card_facts':card_facts,'registered_comparison_facts':comparison_facts,'experiment_link_ids':[link['id'] for link in item_links],
                'verified_comparison_ids':comparison_ids,'lineage_error_codes':link_errors,'migration_acceptance_verified':False},
            reason='AUTHORITATIVE_MIGRATION_ACCEPTANCE_MISSING' if card_facts else 'NO_VERIFIED_REGISTERED_ADAPTATION_CARD',provenance=provenance,api_path='/api/v1/research-items/'+row['id'])
    for row in source_rows:
        value=json.loads(row['data'])
        if value.get('status')!='CONFLICT_REVIEW':continue
        # Field decisions never erase the source-wide conflict: resolving one title
        # cannot silently resolve author/date/identifier conflicts.
        result.add('version_conflicts','source_record',row['id'],row['created_at'],'SUCCESS',row,
            facts={'state':'CONFLICT_REVIEW','item_id':row['item_id'],'field_decision_count':sum(r['item_id']==row['item_id'] for r in field_decisions)},reason='SOURCE_WIDE_CONFLICT_NOT_AUTOCLEARED_BY_ONE_FIELD',api_path='/api/v1/research-items/'+row['item_id']+'/identity')
    for receipt in result.rows(c,'library_search_imports','catalog'):
        value=json.loads(receipt['data'])
        if not value.get('candidate_item_ids'):continue
        from .library_identity import conflict_view
        try:resolved=conflict_view(c,value)['current_status']=='ADJUDICATED';reason=None
        except HTTPException as exc:resolved=False;reason=error_code(exc)
        result.add('version_conflicts','search_import',receipt['id'],value.get('created_at'),'FAILURE' if resolved else 'SUCCESS',receipt,
            facts={'state':'ADJUDICATED' if resolved else 'CONFLICT_REVIEW'},reason=reason,api_path='/api/v1/research-import-conflicts/'+receipt['id'])
    for row in versions:
        good=False;reason='NO_LEGAL_ACCESSIBLE_ORIGINAL';value=json.loads(row['data'])
        try:
            value=_get(c,'research_version',row['id']);docs.require_rights(value,'local_parse')
            if value.get('sha256'):verify_asset(Path(var),value);good=True
            for asset in asset_rows:
                if asset['version_id']==row['id']:
                    supplied=json.loads(asset['data']);docs.source_bytes(var,supplied)
                    if supplied.get('status') in {'VERIFIED_READABLE','VERIFIED'}:good=True
            if good:reason=None
        except (HTTPException,ValueError,OSError) as exc:reason=error_code(exc);good=False
        result.add('fulltext_availability','research_version',row['id'],row['created_at'],'SUCCESS' if good else 'FAILURE',row,
            facts={'state':'AVAILABLE_ORIGINAL' if good else 'UNAVAILABLE','item_id':row['item_id'],'asset_scope':'REGISTERED_ORIGINAL_NOT_ASSUMED_FULL_PAPER'},reason=reason,api_path='/api/v1/research-items/'+row['item_id'])
    tasks={r['id']:json.loads(r['data']) for r in result.rows(c,'document_task','catalog')}
    parsed_tasks={}
    for row in result.rows(c,'document_parse','catalog'):
        value=json.loads(row['data']);task=tasks.get(value.get('task_id'),{});reason=None;good=False
        try:
            parsed=docs.published(var,'document_parse',row['id']);task=tasks.get(parsed['task_id'],{})
            good=bool(parsed.get('segments')) and parsed.get('status') not in {'FAILED','NEEDS_OCR','PARTIAL'}
        except (HTTPException,ValueError,OSError) as exc:parsed={};reason=error_code(exc)
        parsed_tasks[task.get('id')]=good
        created=task.get('created_at') or (jobs.get(task.get('job_id')) or {}).get('created_at')
        result.add('parse_quality','document_parse',row['id'],created,'SUCCESS' if good else 'FAILURE',row,
            facts={'state':parsed.get('status','UNVERIFIED'),'segments':len(parsed.get('segments',[])),'semantic_quality_verified':False},reason=reason,api_path='/api/v1/document-jobs/parses/'+row['id'])
    for task in tasks.values():
        job=jobs.get(task.get('job_id'),{});state=job.get('status','MISSING_JOB');created=task.get('created_at') or job.get('created_at')
        if task.get('kind')=='document_parse':
            result.add('journey_completion','document_task',task['id'],created,'SUCCESS' if state=='SUCCEEDED' and parsed_tasks.get(task['id']) else 'FAILURE' if state in {'FAILED','CANCELLED','SUCCEEDED'} else 'EXCLUDED',task,
                facts={'state':state,'journey':'LEGAL_ORIGINAL_TO_PUBLISHED_PARSE'},api_path='/api/v1/jobs/'+task.get('job_id','missing'))
    for row in result.rows(c,'library_translation_editions','catalog'):
        good=False;reason=None;value={}
        try:value=translations._view(c,var,row['id']);good=value['current_eligibility']['eligible']
        except (HTTPException,ValueError,OSError) as exc:reason=error_code(exc)
        result.add('translation_quality','translation_edition',row['id'],value.get('created_at'),'SUCCESS' if good else 'FAILURE',row,
            facts={'state':value.get('status','UNVERIFIED'),'human_semantic_goldens_verified':False,'coverage':value.get('coverage')},reason=reason,
            provenance='SYNTHETIC' if value.get('origin')=='SYNTHETIC_FIXTURE' else 'UNKNOWN',api_path='/api/v1/translation-editions/'+row['id'])
    for row in evidence_rows:
        value=json.loads(row['data']);reason=None
        try:
            lineage.resolve_evidence(c,var,value['item_id'],value['version_id'],row['id'])
            current=lineage.source_eligibility(c,value['item_id'],[value['version_id']])
            good=current['eligible'] and translations.evidence_eligibility(c,var,[row['id']])['eligible']
        except (HTTPException,ValueError,KeyError,OSError) as exc:good=False;reason=error_code(exc)
        result.add('effective_evidence','evidence',row['id'],value.get('created_at'),'SUCCESS' if good else 'FAILURE',row,
            facts={'state':'CURRENT' if good else 'REVIEW_REQUIRED','item_id':value.get('item_id'),'version_id':value.get('version_id')},reason=reason,api_path='/api/v1/research-items/'+str(value.get('item_id')))
    linked={json.loads(r['data']).get('integration_card_id') for r in links+adoptions}
    for row in cards:
        value=json.loads(row['data']);reason=None
        try:
            value=governance._card(c,var,row['id']);good=lineage.source_eligibility(c,value['item_id'],[value['version_id']])['eligible'] and translations.evidence_eligibility(c,var,value['evidence_ids'])['eligible']
        except (HTTPException,ValueError,KeyError,OSError) as exc:good=False;reason=error_code(exc)
        result.add('research_evidence_completeness','integration_card',row['id'],value.get('created_at'),'SUCCESS' if good else 'FAILURE',row,
            facts={'state':'FIXED_DOSSIER_CURRENT' if good else 'INCOMPLETE_OR_REVIEW_REQUIRED','evidence_ids':value.get('evidence_ids',[])},reason=reason,api_path='/api/v1/research-items/'+row['item_id']+'/integration-cards')
        try:waiting_seconds=max(0,int((result.observed-stamp(value['created_at'])).total_seconds()))
        except (ValueError,KeyError):waiting_seconds=None
        result.add('candidate_waiting','integration_card',row['id'],value.get('created_at'),'SUCCESS' if row['id'] not in linked else 'FAILURE',row,
            facts={'state':'WAITING' if row['id'] not in linked else 'LINKED','waiting_seconds':waiting_seconds},api_path='/api/v1/research-items/'+row['item_id']+'/integration-cards')
    for row in adoptions:
        value=json.loads(row['data']);reason=None
        try:value=governance._adoption(c,var,row['id']);state=value['effective_status']
        except (HTTPException,ValueError,KeyError,OSError) as exc:state='INTEGRITY_FAILURE';reason=error_code(exc)
        result.add('adoption_decisions','adoption',row['id'],value.get('created_at'),'SUCCESS' if state=='APPROVED_RESEARCH_ONLY' else 'EXCLUDED' if state=='REQUESTED' else 'FAILURE',row,
            facts={'state':state,'live_permission':False,'shadow_permission':False},reason=reason,api_path='/api/v1/research-adoptions/'+row['id'])
    reservations={r['id']:r for r in result.rows(business,'budget_reservations','business')}
    for task in tasks.values():
        reservation=reservations.get(task.get('budget_reservation_id'));created=task.get('created_at') or (jobs.get(task.get('job_id')) or {}).get('created_at')
        known=bool(reservation and reservation['actual_cents'] is not None)
        result.add('unit_document_cost','document_task',task['id'],created,'SUCCESS' if known else 'EXCLUDED',task,
            facts={'state':reservation['status'] if reservation else 'NO_COST_OBSERVATION','actual_cost_unknown':not known,
                'actual_cny':str(Decimal(reservation['actual_cents'])/100) if known else None,
                'estimate_cny':str(Decimal(reservation['estimate_cents'])/100) if reservation else None},reason=None if known else 'ACTUAL_COST_UNKNOWN',api_path='/api/v1/jobs/'+task.get('job_id','missing'))


def _engineering(result,var,project_root,c):
    from .operational_observations import collect_engineering
    engineering=collect_engineering(var,project_root)
    for metric in ('severe_defects','backup_drills','interface_compatibility'):
        source=engineering.get(metric,{'availability':'UNAVAILABLE','objects':[]})
        values=source.get('objects',[])
        if len(values)>LIMIT:fail('METRICS_SCAN_BUDGET','工程指标对象超过预算',422)
        result.inventory.append({'source':'engineering:'+metric,'rows':len(values),'sha256':digest(values),'availability':source['availability'],'error_code':source.get('reason')})
        if source['availability']!='AVAILABLE':result.unavailable([metric],source.get('reason','ENGINEERING_SOURCE_UNAVAILABLE'))
        for value in values:
            outcome=value['outcome'];rawfacts=value.get('facts',{})
            # No free-form triage reason, arbitrary error message, token or provider
            # configuration is copied into downloadable operating reports.
            facts={key:rawfacts[key] for key in ('severity','backup_id','scope','result','case_ids','code_version','manifest_sha256','restored_file_count') if key in rawfacts}
            facts['state']=outcome
            if metric=='severe_defects':outcome='SUCCESS' if outcome=='FAILURE' else 'FAILURE' if outcome=='SUCCESS' else outcome
            path=value.get('api_path');path='/api/v1'+path if path and not path.startswith('/api/v1/') else path
            result.add(metric,'engineering_observation',value['id'],value.get('occurred_at'),outcome,value,facts=facts,
                reason=','.join(value.get('reason_codes',[])) or None,provenance=value.get('provenance','UNKNOWN'),api_path=path)
    for row in result.rows(c,'budgets','business'):
        result.add('budgets','budget',row['category'],result.observed.isoformat(),'SUCCESS',row,
            facts={'state':'CURRENT_BUDGET','limit_cny':str(Decimal(row['limit_cents'])/100),'spent_cny':str(Decimal(row['spent_cents'])/100),
                'reserved_cny':str(Decimal(row['reserved_cents'])/100),'occupied_cny':str(Decimal(row['spent_cents']+row['reserved_cents'])/100),
                'window_scope':'CURRENT_SNAPSHOT_NOT_HISTORICAL_COHORT'},provenance='OPERATIONAL',api_path='/api/v1/budgets',current_snapshot=True)


def read_report(var,identifier):
    with database(var) as c:
        row=c.execute('SELECT data FROM operational_metrics_reports WHERE id=?',(identifier,)).fetchone()
    if not row:fail('METRICS_REPORT_NOT_FOUND','运营快照不存在',404)
    envelope=json.loads(row['data']);pending_guard(envelope)
    if set(envelope)!={'id','publication_ref'} or envelope['id']!=identifier:fail('METRICS_REPORT_INTEGRITY','指标快照引用异常',409)
    manifest=verify_publication(var,envelope['publication_ref'])
    if manifest['owner_kind']!='operational_metrics_report' or manifest['owner_id']!=identifier:fail('METRICS_REPORT_INTEGRITY','指标快照发布身份异常',409)
    raw=(Path(var)/manifest['path']).read_bytes();value=json.loads(raw)
    if value.get('id')!=identifier or value.get('content_sha256')!=digest({k:v for k,v in value.items() if k!='content_sha256'}):fail('METRICS_REPORT_INTEGRITY','指标快照摘要异常',409)
    return {**value,'publication_ref':envelope['publication_ref']},raw


@router.post('/operational-metrics/reports',status_code=201)
def create(body:ReportInput,request:Request):
    if actor(request) not in {'owner','researcher'}:fail('FORBIDDEN','仅研究者或所有者可生成运营快照',403)
    var=request.app.state.var_dir;root=Path(getattr(request.app.state,'project_root',Path(__file__).resolve().parents[2]))
    value=collect_report(var,root,body);value['content_sha256']=digest(value)
    with db(request) as c:
        reference=stage_json(var,'operational_metrics_report',value['id'],uid('manual'),value)
        c.execute('INSERT INTO operational_metrics_reports VALUES(?,?,?)',(value['id'],value['created_at'],json.dumps({'id':value['id'],'publication_intent':reference['publication_id']})))
        bind_after_commit(var,reference['publication_id'])
    return {**value,'publication_ref':reference}


@router.get('/operational-metrics/reports')
def listing(request:Request):
    with db(request) as c:ids=[r['id'] for r in c.execute('SELECT id FROM operational_metrics_reports ORDER BY created_at DESC')]
    items=[]
    for identifier in ids:
        value,_=read_report(request.app.state.var_dir,identifier)
        items.append({key:value[key] for key in ('id','created_at','window','definition_version','content_sha256')})
    return {'items':items}


@router.get('/operational-metrics/reports/{identifier}')
def report(identifier:str,request:Request):return read_report(request.app.state.var_dir,identifier)[0]


@router.get('/operational-metrics/reports/{identifier}/download')
def download(identifier:str,request:Request):
    value,_=read_report(request.app.state.var_dir,identifier)
    raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    return Response(raw,media_type='application/json',headers={'Content-Disposition':'attachment; filename="'+identifier+'.json"'})


@router.get('/operational-metrics/reports/{identifier}/objects/{key}')
def object_detail(identifier:str,key:str,request:Request):
    value,_=read_report(request.app.state.var_dir,identifier)
    if key not in value['objects']:fail('METRICS_OBJECT_NOT_FOUND','对象不属于该指标快照',404)
    return value['objects'][key]
