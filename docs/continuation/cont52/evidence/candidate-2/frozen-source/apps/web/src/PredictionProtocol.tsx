import { useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { api, download } from './api';
import type { Row } from './api';
import { Field, Info, JsonDetails, Table, useMutation } from './ui';

export function protocolBody(base:Row, protocol:Row|null):Row {
  const {prediction_protocol:_protocol,expected_preview_sha256:_anchor,...rest}=base;
  return protocol?{...rest,prediction_protocol:protocol}:rest;
}
// Revision distinguishes A -> B -> A edits and earlier responses with identical inputs.
export function createPreviewGuard(){let key='',revision=0;return {
  update(next:string){if(next!==key){key=next;revision++;}},
  invalidate(){revision++;}, token(){return revision;}, current(token:number){return token===revision;}
};}
export function usePredictionProtocol(baseKey:string){
  const [protocol,setProtocol]=useState<Row|null>(null),[preview,setPreview]=useState<Row|null>(null),[confirmed,setConfirmed]=useState(false);
  const guard=useRef(createPreviewGuard()).current;
  guard.update(baseKey+'\n'+JSON.stringify(protocol));
  const ready=Boolean(preview&&guard.current(preview.revision)&&confirmed);
  function invalidate(){guard.invalidate();setPreview(null);setConfirmed(false);}
  function change(value:Row|null){invalidate();setProtocol(value);}
  function capture(e:FormEvent<HTMLFormElement>){if(!(e.target as HTMLElement).closest('[data-protocol-confirm]'))invalidate();}
  async function inspect(path:string,base:Row){
    invalidate();const revision=guard.token(),body=protocolBody(base,protocol);
    if(!protocol)throw Error('请先启用并填写运行前预测诊断协议。');
    const value=await api(path,'POST',body);
    if(!guard.current(revision))throw Error('预览期间输入已改变，本次响应已作废，请重新预览。');
    if(typeof value.expected_preview_sha256!=='string')throw Error('预览未返回固定摘要，不能创建。');
    setPreview({value,body,revision});return value;
  }
  function creation(base:Row){const body=protocolBody(base,protocol);if(!protocol)return body;
    if(!ready||JSON.stringify(body)!==JSON.stringify(preview?.body))throw Error('输入已变化或尚未确认，请重新预览并明确确认。');
    return {...body,expected_preview_sha256:preview!.value.expected_preview_sha256};
  }
  return {protocol,change,capture,invalidate,inspect,creation,ready,preview:preview&&guard.current(preview.revision)?preview.value:null,confirmed,setConfirmed};
}
export function PredictionProtocolForm({family,state,disabled,onPreview}:{family:string;state:ReturnType<typeof usePredictionProtocol>;disabled:boolean;onPreview:()=>void}){
  const p=state.protocol,edit=(key:string,value:unknown)=>state.change({...p,[key]:value}),spec=p?.diagnostic_spec;
  const editSpec=(key:string,value:unknown)=>edit('diagnostic_spec',{...spec,[key]:value});
  return <section aria-label={family+'运行前预测诊断协议'}><h3>可选运行前预测诊断协议</h3><label><input aria-label={family+'启用运行前预测诊断'} type="checkbox" disabled={disabled} checked={!!p} onChange={e=>state.change(e.target.checked?{question:'',hypothesis:'',primary_diagnostic:'IC',diagnostic_spec:{version:'prediction-diagnostics-v1',group_count:3,score_direction:'HIGHER_IS_BETTER',minimum_cross_section:3,minimum_group_size:1,windows:[]},evaluation_cutoff:''}:null)}/>启用运行前预测诊断</label><Info warning>PRE_RUN_FROZEN 只表示运行前冻结，不是历史盲测。已访问最终集、方法知识污染和外部搜索 UNKNOWN 不会被清除；预测诊断不是交易利润或晋级批准。</Info>{p&&<><fieldset disabled={disabled}><Field label={family+'诊断问题'}><input required aria-label={family+'诊断问题'} maxLength={2000} value={p.question} onChange={e=>edit('question',e.target.value)}/></Field><Field label={family+'诊断假设'}><textarea required aria-label={family+'诊断假设'} maxLength={2000} value={p.hypothesis} onChange={e=>edit('hypothesis',e.target.value)}/></Field><Field label={family+'主要预测诊断'}><select aria-label={family+'主要预测诊断'} value={p.primary_diagnostic} onChange={e=>edit('primary_diagnostic',e.target.value)}>{['IC','RANK_IC','GROUP_STABILITY','MISSING_RATE'].map(v=><option key={v}>{v}</option>)}</select></Field><Field label={family+'分数方向'}><select aria-label={family+'分数方向'} value={spec.score_direction} onChange={e=>editSpec('score_direction',e.target.value)}><option value="HIGHER_IS_BETTER">分数越高越好</option><option value="LOWER_IS_BETTER">分数越低越好</option></select></Field>{[['group_count','分组数',2,10],['minimum_cross_section','最少截面样本',3,20000],['minimum_group_size','每组最少样本',1,20000]].map(([key,label,min,max])=><Field key={String(key)} label={family+label}><input required aria-label={family+label} type="number" min={min} max={max} step={1} value={spec[key]} onChange={e=>editSpec(String(key),Number(e.target.value))}/></Field>)}<Field label={family+'评价截止时点（含时区）'} hint="例如 2024-05-01T15:05:00+08:00；没有成熟标签时保留排除原因，不补零。"><input required aria-label={family+'评价截止时点（含时区）'} value={p.evaluation_cutoff} onChange={e=>edit('evaluation_cutoff',e.target.value)} placeholder="YYYY-MM-DDTHH:mm:ss+08:00"/></Field>{spec.windows.map((w:Row,i:number)=><fieldset key={i}><legend>诊断窗口 {i+1}</legend>{[['id','标识','text'],['start','起始日期','date'],['end','结束日期','date']].map(([key,label,type])=><Field key={key} label={family+'窗口'+(i+1)+label}><input required aria-label={family+'窗口'+(i+1)+label} type={type} value={w[key]} onChange={e=>editSpec('windows',spec.windows.map((v:Row,n:number)=>n===i?{...v,[key]:e.target.value}:v))}/></Field>)}<button type="button" onClick={()=>editSpec('windows',spec.windows.filter((_:Row,n:number)=>n!==i))}>删除{family}窗口 {i+1}</button></fieldset>)}<button type="button" disabled={spec.windows.length>=24} onClick={()=>editSpec('windows',[...spec.windows,{id:'',start:'',end:''}])}>添加{family}诊断窗口</button><Info>未填窗口时不宣称跨窗口稳定性；样本不足、常量、缺失及未成熟均保留在完整分母中。</Info><button type="button" onClick={onPreview}>预览{family}运行前协议</button></fieldset>{state.preview&&<><JsonDetails title={family+'固定预览：协议、输入身份及预算'} value={state.preview}/><p data-testid={family.toLowerCase()+'-protocol-preview-sha'}>{state.preview.expected_preview_sha256}</p><p>{state.preview.semantics} · 盲测资格 {state.preview.blind_status}</p><label data-protocol-confirm><input aria-label={family+'确认当前运行前预览'} type="checkbox" disabled={disabled} checked={state.confirmed} onChange={e=>state.setConfirmed(e.target.checked)}/>确认当前协议、输入与预算；创建不启动训练或最终评价</label></>}</>}{!p&&<Info>沿用旧流程；不声明已有运行前预测诊断协议。原结果可继续使用统一事后评价。</Info>}</section>;
}
export function PredictionProtocolResult({family,id,protocol,evaluation}:{family:'MODEL'|'WALKFORWARD';id:string;protocol?:Row;evaluation?:Row}){
  const {busy,run}=useMutation(),[anchor,setAnchor]=useState('');
  if(!protocol&&!evaluation)return null;
  const text=(v:unknown)=>v==null?'UNKNOWN':typeof v==='object'?JSON.stringify(v):String(v);
  return <section aria-label={family+'固定预测诊断结果'}><h3>固定预测诊断与完整复核</h3><Info warning>PRE_RUN_FROZEN 不等于历史盲测。COMPUTED 仅表示诊断已计算，不是策略 PASS；研究结论 INCONCLUSIVE，实盘未授权。缺少评价表示尚无结果，不补零。</Info><JsonDetails title="固定运行前预测协议" value={protocol}/><Table headers={['身份 / 结果','事实']} rows={['protocol_sha256','subject_id','run_id','scope','evaluation_cutoff','population_sha256','status','research_decision','live_authorized'].map(k=>[k,text(evaluation?.[k])])}/><JsonDetails title="预测诊断与完整样本排除覆盖" value={{diagnostics:evaluation?.diagnostics,exclusion_coverage:evaluation?.exclusion_coverage}}/><button type="button" disabled={busy} onClick={()=>void run(async()=>{const v=await api('/reconstruction/'+family+'/'+encodeURIComponent(id)+'/bundle?scope=DEVELOPMENT');setAnchor(v.bundle_sha256);download(family+'-'+id+'-prediction-reconstruction.json',JSON.stringify(v,null,2));return v;},'开发期统一复核包已下载；不恢复当前权限。')}>下载{family}固定预测诊断复核包</button>{anchor&&<p>请独立保存本次认证导出摘要：<code>{anchor}</code></p>}<p><a href="#reconstruction">前往统一复现：上传实际文件并手工输入独立摘要</a>；不会自动读取最终区间。</p></section>;
}
