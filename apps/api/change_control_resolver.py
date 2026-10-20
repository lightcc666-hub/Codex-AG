"""Read-only typed source resolution for change control; never grants execution authority."""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path
from fastapi import HTTPException
from .core import digest

VERSION = 'change-control-resolver-v1'
MAX_SCAN_ROWS = 5000
MAX_SCAN_BYTES = 64 * 1024 * 1024
MAX_FACT_BYTES = 8 * 1024 * 1024
MAX_NODES = 128
MAX_EDGES = 512
FAMILIES = ('RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT')
OBJECT_TYPES = {'target':'PORTFOLIO','comparison':'COMPARISON','wf_plan':'WALKFORWARD',
                'research_period_report':'PERIOD_REPORT','report':'PORTFOLIO_REPORT',
                'comparison_report':'COMPARISON_REPORT','wf_report':'WALKFORWARD_REPORT',
                'research_report_binding':'REPORT_BINDING'}


def fail(code, message='变更影响来源无法完整解析'):
    raise HTTPException(409, {'code': code, 'message': message})


def normalized_components(source, resolved_plan=None, resolved_rules=None, resolved_model=None, *, resolution_version=3):
    """Version 3 only; historical component resolvers 1/2 remain untouched."""
    from . import research_strategy_governance as gov
    if resolution_version != 3: raise ValueError('COMPONENT_RESOLUTION_VERSION')
    if source['family']=='PERIOD_REPORT':
        if resolved_plan is None: return gov._components(source,resolution_version=2)
        values=normalized_components(resolved_plan)
        # A report policy changes calculation even when its underlying plan does not.
        resolved=values['dependencies']['status']=='RESOLVED' and all(source['content'].get(k) is not None for k in ('source','policy','report_input'))
        values['dependencies']={'status':'RESOLVED' if resolved else 'UNKNOWN','value':{'plan_dependencies':values['dependencies'],
            'report_source':source['content'].get('source'), 'report_policy':source['content'].get('policy'),
            'report_input':source['content'].get('report_input')}}
        return values
    values=gov._components(source,resolved_plan,resolved_rules,resolved_model,resolution_version=2)
    family=source['family']; content=source['content']
    model=source if family=='MODEL' else resolved_model
    if model is not None:
        config=model['content']['config']; snapshot=model['content'].get('feature_set_snapshot')
        if config.get('feature_set_version_id'):
            from .feature_sets import validate_snapshot
            validate_snapshot(snapshot)
            if snapshot['version_id']!=config['feature_set_version_id']: fail('CHANGE_FEATURE_SET_BINDING')
            values['features']={'status':'RESOLVED','value':{'feature_set_snapshot':snapshot,
                'ordered_columns':snapshot['columns'],'ordered_schema':snapshot['schema'],'schema_hash':snapshot['schema_hash']}}
        elif snapshot is not None: fail('CHANGE_UNEXPECTED_FEATURE_SET')
    if family=='MODEL':
        for key in ('portfolio','exit','risk','cost'):
            values[key]={'status':'RESOLVED','value':{'applicability':'NOT_APPLICABLE','reason':'MODEL_DIAGNOSTICS'}}
        values['frequency']={'status':'RESOLVED','value':'daily'}
    if family=='WALKFORWARD':
        # Explicit null portfolio_protocol is a real diagnostic-only plan, not missing data.
        if 'portfolio_protocol' in content and content['portfolio_protocol'] is None:
            for key in ('portfolio','exit','risk','cost'):
                values[key]={'status':'RESOLVED','value':{'applicability':'NOT_APPLICABLE','reason':'EXPLICIT_DIAGNOSTIC_ONLY_PLAN'}}
            config=content.get('model_config',{})
            if 'factors' in config: values['features']={'status':'RESOLVED','value':config['factors']}
            if 'frequency' in content: values['frequency']={'status':'RESOLVED','value':content['frequency']}
    return values


def _preview(var, family, identifier, parent=None):
    from . import research_strategy_governance as gov
    return gov.preview_value(var,gov.SourceInput(family=family,source_id=identifier,parent_version_id=parent),resolution_version=3)


def _projection(manifest, subject):
    from .change_impact_core import canonical_digest
    value={'subject_id':subject,'type':manifest['family'],'id':manifest['source_id'],
           'component_resolution_version':3,'components':manifest['components']}
    return {**value,'sha256':canonical_digest(value)}


def _ref(node): return {key:node[key] for key in ('type','id','sha256')}
def _key(kind, identifier): return (kind, identifier)


class _Inventory:
    """Global bounded typed scan; graph quotas apply only after root reachability."""
    def __init__(self,var):
        self.var=Path(var);self.nodes={};self.links=[];self.errors=[];self.rows=[];self.counts={};self.truncated=False;self.scanned_bytes=0

    def error(self,kind,identifier,reason):
        self.errors.append({'type':kind,'id':identifier,'reason':reason})

    def query(self,filename,table,where='',parameters=()):
        path=self.var/filename
        if not path.is_file():
            self.error('STORAGE',filename,'MISSING_DATABASE');return []
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as c:
            c.row_factory=sqlite3.Row
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                self.error('STORAGE',filename+':'+table,'MISSING_TABLE');return []
            count=c.execute('SELECT COUNT(*) FROM '+table+where,parameters).fetchone()[0]
            self.counts[table]=count
            remaining=max(0,MAX_SCAN_ROWS-len(self.rows))
            results=[]
            for raw in c.execute('SELECT * FROM '+table+where+' ORDER BY id LIMIT ?',(*parameters,remaining+1)):
                row=dict(raw);size=len(json.dumps(row,ensure_ascii=False).encode())
                if self.scanned_bytes+size>MAX_SCAN_BYTES:
                    self.truncated=True;break
                self.scanned_bytes+=size;results.append(row)
        if len(results)>remaining or count>remaining:
            self.truncated=True;results=results[:remaining]
        self.rows.extend({'table':table,'row_sha256':digest(row),'id':row['id']} for row in results)
        return results

    def node(self,kind,identifier,content,sha=None,state='ACTIVE'):
        actual=digest(content)
        if sha is not None and sha!=actual: raise ValueError('CONTENT_SHA256_MISMATCH')
        key=_key(kind,identifier)
        value={'type':kind,'id':identifier,'sha256':actual,'state':state}
        if key in self.nodes and self.nodes[key]!=value: raise ValueError('DUPLICATE_TYPED_IDENTITY')
        self.nodes[key]=value
        return key

    def link(self,dependency,consumer,path,expected=None):
        if not isinstance(dependency[1],str) or not dependency[1]: raise ValueError('MISSING_TYPED_DEPENDENCY:'+path)
        self.links.append((dependency,consumer,path,expected))

    def scan(self):
        from . import research_strategy_governance as gov
        from .portfolio_research import read_object
        model_records={}
        for table,kind in (('experiments','RULE_BASELINE'),('model_experiments','MODEL')):
            for row in self.query('business.sqlite',table):
                try:
                    source=gov._source(self.var,kind,row['id'],resolution_version=3)
                    self.node(kind,row['id'],source['content'],source['source_sha256'])
                    if kind=='MODEL':
                        metadata=json.loads(row['metadata'])
                        model_records[row['id']]={k:metadata.get(k) for k in ('config','config_sha256','artifact')}
                except (HTTPException,ValueError,KeyError,TypeError,OSError) as exc:self.error(kind,row['id'],_reason(exc))
        for row in self.query('business.sqlite','prediction_batches'):
            try:
                from . import artifact_publication as ap
                stored=json.loads(row['data']);ap.pending_guard(stored)
                if set(stored)!={'publication_ref'}: raise ValueError('PREDICTION_PUBLICATION_REFERENCE')
                publication=ap.verify_publication(self.var,stored['publication_ref'])
                if publication['owner_kind']!='prediction' or publication['owner_id']!=row['id']: raise ValueError('PREDICTION_PUBLICATION_OWNER')
                payload=json.loads((self.var/publication['path']).read_text());batch=payload['batch'];lineage=payload['lineage']
                if (batch['batch_id'],batch['model_id'],batch['snapshot_id'],lineage['training_dataset_id'])!=(row['id'],row['model_id'],row['prediction_dataset_id'],row['training_dataset_id']): raise ValueError('PREDICTION_INDEX_BINDING')
                model=model_records.get(row['model_id'])
                if model is None or lineage['model_artifact']!=model.get('artifact') or lineage['legacy_config_sha256']!=model['config_sha256']: raise ValueError('PREDICTION_MODEL_BINDING')
                target=self.node('PREDICTION',row['id'],payload)
                self.link(('MODEL',row['model_id']),target,'prediction_batches.model_id')
            except (HTTPException,ValueError,KeyError,TypeError,OSError) as exc:self.error('PREDICTION',row['id'],_reason(exc))
        kinds=tuple(OBJECT_TYPES)
        where=' WHERE kind IN ('+','.join('?' for _ in kinds)+')'
        for row in self.query('business.sqlite','portfolio_objects',where,kinds):
            kind=OBJECT_TYPES[row['kind']]
            try:
                obj=read_object(self.var,row['id'],row['kind']);content=obj['content'];target=self.node(kind,row['id'],content,obj['content_sha256'])
                if kind=='PORTFOLIO':
                    self.link(('PREDICTION',content['inputs']['prediction_batch_id']),target,'target.inputs.prediction_batch_id',content['input_hashes']['prediction'])
                elif kind=='COMPARISON':
                    self.link(('PORTFOLIO',content['config']['target_id']),target,'comparison.config.target_id',content['input_hashes']['target'])
                    self.link(('MODEL',content['model_diagnostics']['model_id']),target,'comparison.model_diagnostics.model_id')
                elif kind=='PORTFOLIO_REPORT':
                    self.link(('PORTFOLIO',content['target_id']),target,'portfolio_report.target_id')
                elif kind=='COMPARISON_REPORT':
                    self.link(('COMPARISON',content['comparison_id']),target,'comparison_report.comparison_id',content['manifest_hash'])
                elif kind=='WALKFORWARD_REPORT':
                    self.link(('WALKFORWARD',content['plan_id']),target,'walkforward_report.plan_id',content['manifest_hash'])
                elif kind=='REPORT_BINDING':
                    self.link(('WALKFORWARD',content['plan_id']),target,'report_binding.plan_id')
                elif kind=='PERIOD_REPORT':
                    if content['source']['plan_id']!=content['report_input']['plan_id']: raise ValueError('REPORT_PLAN_BINDING')
                    self.link(('WALKFORWARD',content['report_input']['plan_id']),target,'period_report.report_input.plan_id',content['source']['plan_sha256'])
                    self.link(('WALKFORWARD_REPORT',content['source']['development_report_id']),target,'period_report.source.development_report_id',content['source']['development_report_sha256'])
            except (HTTPException,ValueError,KeyError,TypeError,OSError) as exc:self.error(kind,row['id'],_reason(exc))
        for row in self.query('business.sqlite','shadow_strategies'):
            try:
                content=json.loads(row['content']);target=self.node('SHADOW_STRATEGY',row['id'],content,row['sha'])
                if row['id']!='shs_'+digest(content)[:24] or content['model_experiment_id']!=content['config']['model_experiment_id'] or digest(content['model'])!=content['model_sha256']:raise ValueError('SHADOW_MODEL_BINDING')
                model=model_records.get(content['model_experiment_id'])
                from .models import ModelExperiment
                if model is None or ModelExperiment.model_validate(model['config']).model_dump(mode='json')!=content['model_config'] or model.get('artifact',{}).get('sha256')!=content['model_sha256']:raise ValueError('SHADOW_MODEL_CONFIG_BINDING')
                self.link(('MODEL',content['model_experiment_id']),target,'shadow_strategy.model_experiment_id')
            except (HTTPException,ValueError,KeyError,TypeError,OSError) as exc:self.error('SHADOW_STRATEGY',row['id'],_reason(exc))
        for row in self.query('business.sqlite','shadow_daily_runs'):
            try:
                content=json.loads(row['content'])
                if content['id']!=row['id'] or content['strategy_version']!=row['strategy_id']:raise ValueError('SHADOW_DAILY_BINDING')
                target=self.node('DAILY_RUN',row['id'],{'content':content,'status':row['status'],'fence':row['fence']})
                self.link(('SHADOW_STRATEGY',row['strategy_id']),target,'shadow_daily_runs.strategy_id')
            except (ValueError,KeyError,TypeError) as exc:self.error('DAILY_RUN',row['id'],_reason(exc))
        for row in self.query('business.sqlite','shadow_report_objects'," WHERE kind IN ('REPORT','REVIEW')"):
            try:
                content=json.loads(row['content']);prefix='shr_' if row['kind']=='REPORT' else 'shv_'
                if row['id']!=prefix+digest(content)[:24]:raise ValueError('SHADOW_REPORT_HASH')
                target=self.node('SHADOW_REPORT',row['id'],content)
                self.link(('SHADOW_STRATEGY',content['strategy_version']),target,'shadow_report.strategy_version')
                if row['kind']=='REPORT':
                    for entry in content['daily_records']:
                        self.link(('DAILY_RUN',entry['run_id']),target,'shadow_report.daily_records.run_id')
            except (ValueError,KeyError,TypeError) as exc:self.error('SHADOW_REPORT',row['id'],_reason(exc))
        for row in self.query('ledger_shadow.sqlite','research_simulation_bindings'):
            try:
                content=json.loads(row['manifest_json'])
                if row['id']!='sim_binding_'+row['sha256'][:32]:raise ValueError('LOCAL_BINDING_ID')
                target=self.node('LOCAL_BINDING',row['id'],content,row['sha256'])
                source=content['source']
                if source['family'] not in ('PORTFOLIO','COMPARISON'):raise ValueError('LOCAL_BINDING_FAMILY')
                self.link((source['family'],source['source_id']),target,'local_binding.source.source_id',source['source_sha256'])
                history=gov.history_value(self.var,source['strategy_version_id'])
                manifest=history['version']['content']['manifest']
                if any(manifest[k]!=source[k] for k in ('family','source_id','source_sha256')):raise ValueError('LOCAL_BINDING_STRATEGY_SOURCE')
            except (HTTPException,ValueError,KeyError,TypeError,OSError) as exc:self.error('LOCAL_BINDING',row['id'],_reason(exc))
        for row in self.query('ledger_shadow.sqlite','research_simulation_applications'):
            try:
                if row['id']!='sim_application_'+digest({'binding':row['binding_id'],'item':row['target_item_id']})[:32]:raise ValueError('LOCAL_APPLICATION_IDENTITY')
                target=self.node('LOCAL_APPLICATION',row['id'],row)
                self.link(('LOCAL_BINDING',row['binding_id']),target,'local_application.binding_id')
            except (ValueError,KeyError,TypeError) as exc:self.error('LOCAL_APPLICATION',row['id'],_reason(exc))
        return self

    def graph(self,root):
        root_key=_key(root['type'],root['id']);selected={root_key};edges=[]
        # Integrity and missing references are checked globally, including edges not yet reachable.
        for source,target,path,expected in self.links:
            if source not in self.nodes or target not in self.nodes:self.error(target[0],target[1],'MISSING_DEPENDENCY:'+path)
            elif expected is not None and self.nodes[source]['sha256']!=expected:self.error(target[0],target[1],'DEPENDENCY_SHA256:'+path)
        changed=True
        while changed:
            changed=False
            for source,target,path,expected in self.links:
                if source in selected and target not in selected:
                    selected.add(target);changed=True
        graph_truncated=len(selected)>MAX_NODES
        ordered=sorted(selected,key=lambda k:(k!=root_key,k))[:MAX_NODES];selected=set(ordered)
        nodes=[]
        for key in ordered:
            if key==root_key: nodes.append({**root,'state':'ACTIVE'})
            elif key in self.nodes:nodes.append(self.nodes[key])
            else:nodes.append({'type':key[0],'id':key[1],'sha256':digest({'missing':key}),'state':'UNKNOWN'})
        refs={_key(n['type'],n['id']):_ref(n) for n in nodes}
        for source,target,path,expected in self.links:
            if source in selected and target in selected:
                edges.append({'source':refs[source],'target':refs[target],
                    'provenance':{'resolver':VERSION+':'+path,'source_ref':refs[target],'relation':'DEPENDS_ON'}})
        if len(edges)>MAX_EDGES:graph_truncated=True;edges=edges[:MAX_EDGES]
        coverage={'version':VERSION+':'+digest({'rows':self.rows,'counts':self.counts,'errors':self.errors}),
            'complete':not (self.errors or self.truncated or graph_truncated),'truncated':self.truncated or graph_truncated}
        return {'nodes':nodes,'edges':edges,'roots':[_ref(root)],'coverage':coverage}, {'scanned_rows':len(self.rows),
            'counts':self.counts,'unrelated_nodes':len(self.nodes)-len(selected & self.nodes.keys()),'errors':self.errors,
            'scan_inventory_sha256':digest(self.rows),'global_scan_limit':MAX_SCAN_ROWS,'scanned_bytes':self.scanned_bytes,'global_scan_bytes_limit':MAX_SCAN_BYTES,'reachable_node_limit':MAX_NODES,'reachable_edge_limit':MAX_EDGES}


def _reason(exc):
    if isinstance(exc,HTTPException):return exc.detail.get('code','HTTP_ERROR') if isinstance(exc.detail,dict) else 'HTTP_ERROR'
    return str(exc)[:160]


def resolve_change_inputs(var,before_strategy_version_id,candidate=None):
    from . import research_strategy_governance as gov
    history=gov.history_value(var,before_strategy_version_id)
    old=history['version']['content']['manifest']
    original=gov._source(var,old['family'],old['source_id'],resolution_version=old.get('component_resolution_version',1))
    if original!=old['source']:fail('CHANGE_BEFORE_SOURCE_CHANGED')
    before_preview=_preview(var,old['family'],old['source_id'])
    if candidate is None: candidate={'family':old['family'],'source_id':old['source_id']}
    body=gov.SourceInput.model_validate(candidate)
    if body.family!=old['family']:fail('CHANGE_CANDIDATE_FAMILY')
    after_preview=_preview(var,body.family,body.source_id,body.parent_version_id)
    before=_projection(before_preview['manifest'],before_strategy_version_id)
    after=_projection(after_preview['manifest'],before_strategy_version_id)
    inventory=_Inventory(var).scan();graph,details=inventory.graph(_ref(before))
    facts=[];fact_bytes=2048
    for node in graph['nodes']:
        key=(node['type'],node['id'])
        if key not in inventory.nodes: continue
        try: content=_load_fact_content(var,*key)
        except (HTTPException,ValueError,KeyError,TypeError,OSError,sqlite3.Error): fail('CHANGE_SCAN_SOURCE_CHANGED')
        if digest(content)!=inventory.nodes[key]['sha256']: fail('CHANGE_SCAN_SOURCE_CHANGED')
        fact={'type':key[0],'id':key[1],'content_sha256':digest(content),'content':content}
        size=len(json.dumps(fact,ensure_ascii=False).encode())
        if fact_bytes+size>MAX_FACT_BYTES:
            graph['coverage'].update(complete=False,truncated=True);details['fact_bytes_truncated']=True;break
        facts.append(fact);fact_bytes+=size
    scan_facts={'version':VERSION,'nodes':facts,'global_inventory_scope':'EXTERNALLY_ANCHORED_BOUNDED_SCAN_DECLARATION_NOT_DATABASE_RECONSTRUCTION',
        'root_binding_scope':'CALLER_MUST_BIND_ROOT_RAW_SHA_TO_RESOLVED_MANIFEST_AND_PROJECTION',
        'scan_inventory_sha256':details['scan_inventory_sha256']}
    unresolved=[{'side':side,'component':key} for side,projection in [('before',before),('after',after)]
        for key,value in projection['components'].items() if value['status']!='RESOLVED']
    if unresolved:graph['coverage']['complete']=False;details['unresolved_components']=unresolved
    return {'before':before,'after':after,'before_source':before_preview['manifest']['source'],
        'after_source':after_preview['manifest']['source'],'before_manifest':old,
        'before_head_sha256':history['head_sha256'],'graph':graph,'coverage':graph['coverage'],'scan_details':details,
        'resolved_objects':{'before':before_preview['manifest'],'after':after_preview['manifest']},'scan_facts':scan_facts,
        'live_authorized':False}



def _read_fact_row(var,filename,table,identifier):
    with sqlite3.connect((Path(var)/filename).resolve().as_uri()+'?mode=ro',uri=True) as connection:
        connection.row_factory=sqlite3.Row
        row=connection.execute('SELECT * FROM '+table+' WHERE id=?',(identifier,)).fetchone()
    if row is None: raise ValueError('FACT_SOURCE_DISAPPEARED')
    return dict(row)


def _load_fact_content(var,kind,identifier):
    """Re-read only reachable bodies; unrelated scanned publication bodies are not retained."""
    if kind in ('MODEL','RULE_BASELINE'):
        from .research_strategy_governance import _source
        return _source(var,kind,identifier,resolution_version=3)['content']
    object_kind=next((key for key,value in OBJECT_TYPES.items() if value==kind),None)
    if object_kind:
        from .portfolio_research import read_object
        return read_object(var,identifier,object_kind)['content']
    if kind=='PREDICTION':
        from . import artifact_publication as ap
        row=_read_fact_row(var,'business.sqlite','prediction_batches',identifier)
        stored=json.loads(row['data']);ap.pending_guard(stored)
        if set(stored)!={'publication_ref'}:raise ValueError('FACT_PREDICTION_REFERENCE')
        publication=ap.verify_publication(var,stored['publication_ref'])
        if publication['owner_kind']!='prediction' or publication['owner_id']!=identifier:raise ValueError('FACT_PREDICTION_OWNER')
        return json.loads((Path(var)/publication['path']).read_text())
    table={'SHADOW_STRATEGY':'shadow_strategies','DAILY_RUN':'shadow_daily_runs','SHADOW_REPORT':'shadow_report_objects'}.get(kind)
    if table:
        row=_read_fact_row(var,'business.sqlite',table,identifier);content=json.loads(row['content'])
        return {'content':content,'status':row['status'],'fence':row['fence']} if kind=='DAILY_RUN' else content
    if kind in ('LOCAL_BINDING','LOCAL_APPLICATION'):
        row=_read_fact_row(var,'ledger_shadow.sqlite','research_simulation_bindings' if kind=='LOCAL_BINDING' else 'research_simulation_applications',identifier)
        return json.loads(row['manifest_json']) if kind=='LOCAL_BINDING' else row
    raise ValueError('FACT_UNKNOWN_KIND')

def _fact_dependencies(kind,c):
    """Typed schema fields only; no arbitrary recursive ID discovery."""
    if kind=='PREDICTION': return [(('MODEL',c['batch']['model_id']),'prediction_batches.model_id',None)]
    if kind=='PORTFOLIO': return [(('PREDICTION',c['inputs']['prediction_batch_id']),'target.inputs.prediction_batch_id',c['input_hashes']['prediction'])]
    if kind=='COMPARISON': return [(('PORTFOLIO',c['config']['target_id']),'comparison.config.target_id',c['input_hashes']['target']),
        (('MODEL',c['model_diagnostics']['model_id']),'comparison.model_diagnostics.model_id',None)]
    if kind=='PORTFOLIO_REPORT': return [(('PORTFOLIO',c['target_id']),'portfolio_report.target_id',None)]
    if kind=='COMPARISON_REPORT': return [(('COMPARISON',c['comparison_id']),'comparison_report.comparison_id',c['manifest_hash'])]
    if kind=='WALKFORWARD_REPORT': return [(('WALKFORWARD',c['plan_id']),'walkforward_report.plan_id',c['manifest_hash'])]
    if kind=='REPORT_BINDING': return [(('WALKFORWARD',c['plan_id']),'report_binding.plan_id',None)]
    if kind=='PERIOD_REPORT':
        if c['source']['plan_id']!=c['report_input']['plan_id']: raise ValueError('FACT_REPORT_PLAN_BINDING')
        return [(('WALKFORWARD',c['report_input']['plan_id']),'period_report.report_input.plan_id',c['source']['plan_sha256']),
                (('WALKFORWARD_REPORT',c['source']['development_report_id']),'period_report.source.development_report_id',c['source']['development_report_sha256'])]
    if kind=='SHADOW_STRATEGY': return [(('MODEL',c['model_experiment_id']),'shadow_strategy.model_experiment_id',None)]
    if kind=='DAILY_RUN': return [(('SHADOW_STRATEGY',c['content']['strategy_version']),'shadow_daily_runs.strategy_id',None)]
    if kind=='SHADOW_REPORT':
        return [(('SHADOW_STRATEGY',c['strategy_version']),'shadow_report.strategy_version',None)]+[
            (('DAILY_RUN',r['run_id']),'shadow_report.daily_records.run_id',None) for r in c.get('daily_records',[])]
    if kind=='LOCAL_BINDING':
        if c['source']['family'] not in ('PORTFOLIO','COMPARISON'): raise ValueError('FACT_LOCAL_BINDING_FAMILY')
        return [((c['source']['family'],c['source']['source_id']),'local_binding.source.source_id',c['source']['source_sha256'])]
    if kind=='LOCAL_APPLICATION':return [(('LOCAL_BINDING',c['binding_id']),'local_application.binding_id',None)]
    if kind in ('MODEL','RULE_BASELINE','WALKFORWARD'):return []
    raise ValueError('UNKNOWN_FACT_NODE_TYPE')


def verify_resolved_graph(graph,scan_facts):
    """Re-derive reachable edges from hashed raw facts, not from provenance labels.

    Does not prove that an unprovided database has no other consumers. Global
    inventory completeness and origin require the retained external bundle anchor.
    Root projection/source binding is checked by the caller against its manifest.
    """
    if scan_facts.get('version')!=VERSION: raise ValueError('FACT_VERSION')
    if len(json.dumps(scan_facts,ensure_ascii=False).encode())>MAX_FACT_BYTES:raise ValueError('FACT_BYTES_LIMIT')
    nodes={(n['type'],n['id']):n for n in graph['nodes']}
    roots={(r['type'],r['id']) for r in graph['roots']}
    facts={(f['type'],f['id']):f for f in scan_facts['nodes']}
    if len(facts)!=len(scan_facts['nodes']) or set(facts)!=set(nodes):raise ValueError('FACT_NODE_COVERAGE')
    for key,fact in facts.items():
        if digest(fact['content'])!=fact['content_sha256']:raise ValueError('FACT_CONTENT_HASH')
        if key not in roots and fact['content_sha256']!=nodes[key]['sha256']:raise ValueError('FACT_NODE_HASH')
    expected=[]
    for consumer,fact in facts.items():
        for dependency,path,sha in _fact_dependencies(consumer[0],fact['content']):
            if dependency not in nodes:continue
            if sha is not None and sha!=facts[dependency]['content_sha256']:raise ValueError('FACT_DEPENDENCY_HASH')
            ref=_ref(nodes[consumer])
            expected.append({'source':_ref(nodes[dependency]),'target':ref,
                'provenance':{'resolver':VERSION+':'+path,'source_ref':ref,'relation':'DEPENDS_ON'}})
    if sorted(expected,key=digest)!=sorted(graph['edges'],key=digest):raise ValueError('FACT_EDGE_DERIVATION')
    return {'status':'VERIFIED_REACHABLE_FACTS','node_count':len(facts),'edge_count':len(expected),
        'root_source_bindings':[{'type':kind,'id':identifier,'source_sha256':facts[(kind,identifier)]['content_sha256']} for kind,identifier in sorted(roots)],
        'whole_database_reconstructed':False,'global_completeness':'EXTERNALLY_ANCHORED_BOUNDED_SCAN_DECLARATION'}
