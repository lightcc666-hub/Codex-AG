import { useRef, useState } from 'react';
import { api, ApiError, items, useResource } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, ResourceState, Table, useMutation } from './ui';
import { featurePublication } from './featureSet';

type Pending = {path: string; body: Row; kind: 'feature' | 'set' | 'withdraw'};
export function FeatureSetPanel({onPublished}: {onPublished: (id: string) => void}) {
  const registry = useResource('/research/features/operators');
  const definitions = useResource('/research/features'), sets = useResource('/research/feature-sets');
  const [name,setName] = useState('历史价格动量'), [hypothesis,setHypothesis] = useState('仅使用当前及过去交易会话的价格变化'), [expression,setExpression] = useState('close / lag(close, 1) - 1');
  const [order,setOrder] = useState<string[]>([]), [preview,setPreview] = useState<Row|null>(null), [setPreviewResult,setSetPreview] = useState<Row|null>(null), [published,setPublished] = useState<Row|null>(null), [pending,setPending] = useState<Pending|null>(null);
  const {busy,run} = useMutation(), revision = useRef(0);
  const body = {name,hypothesis,expression}, setBody = {feature_version_ids:order};
  const key = JSON.stringify(body), setKey = JSON.stringify(setBody);
  function edit(){revision.current++;setPreview(null);}
  function changeOrder(value:string[]){revision.current++;setOrder(value);setSetPreview(null);}
  async function inspect(kind:'feature'|'set') {
    const current = ++revision.current, input = kind==='feature'?body:setBody;
    if(kind==='feature')setPreview(null);else setSetPreview(null);
    const result = await api(kind==='feature'?'/research/features/preview':'/research/feature-sets/preview','POST',input);
    if(current!==revision.current)throw Error('预览期间输入已改变，请重新预览。');
    const value = {inputKey:JSON.stringify(input),value:result};
    if(kind==='feature')setPreview(value);else setSetPreview(value);
  }
  async function write(request:Pending) {
    try {
      const result = await api(request.path,'POST',request.body);setPending(null);definitions.refresh();sets.refresh();
      setPreview(null);setSetPreview(null);setPublished(result);
      if(request.kind==='set')onPublished(result.id);
      return result;
    } catch(error) {if(error instanceof ApiError&&error.idempotencyKey)setPending(request);throw error;}
  }
  const disabled = busy || Boolean(pending);
  return <Panel title="受限价量因子与不可变 FeatureSet" subtitle="预览时间与单位 → 发布定义 → 明确列序 → 绑定本地模型">
    <Info warning>首包仅支持 RAW 原始价量与无公司行为数据。字段和算子由服务端登记；未来引用、标签、任意代码及网络调用会被拒绝。窗口按交易会话，缺失不补零。标准化只使用训练窗口。FeatureSet 暂不支持 WALKFORWARD 或已发布模型配置。</Info>
    <ResourceState resource={registry}/><JsonDetails title="当前登记字段、算子与执行上限" value={registry.data}/><ResourceState resource={definitions}/><ResourceState resource={sets}/>
    <fieldset disabled={disabled}><legend>新因子定义</legend>
      <Field label="因子中文名称"><input aria-label="因子中文名称" maxLength={120} value={name} onChange={e=>{edit();setName(e.target.value);}}/></Field>
      <Field label="因子研究假设"><textarea aria-label="因子研究假设" maxLength={2000} value={hypothesis} onChange={e=>{edit();setHypothesis(e.target.value);}}/></Field>
      <Field label="受限价量表达式" hint="例如 close / lag(close, 1) - 1；支持已登记的四则、lag、rolling_mean、rolling_std。"><textarea aria-label="受限价量表达式" maxLength={2000} value={expression} onChange={e=>{edit();setExpression(e.target.value);}}/></Field>
      <button type="button" className="button secondary" onClick={()=>void run(()=>inspect('feature'),'因子预览已返回，请核对单位、时间与预算。')}>预览受限因子</button>
      {preview?.inputKey===key&&<><Table headers={['检查项','服务端预览']} rows={[
        ['所需字段',(preview.value.content?.analysis?.required_fields||[]).join(', ')],
        ['交易会话回看',String(preview.value.content?.analysis?.lookback??'UNKNOWN')],
        ['单位（价格幂 / 股数幂）',JSON.stringify(preview.value.content?.analysis?.output_unit??'UNKNOWN')],
        ['最大未来偏移',String(preview.value.content?.analysis?.max_future_offset??'UNKNOWN')],
        ['研究视图',preview.value.content?.analysis?.research_view??'UNKNOWN'],
        ['缺失政策',preview.value.content?.analysis?.missing_policy??'UNKNOWN'],
        ['AST 节点 / 估计操作数',String(preview.value.content?.analysis?.node_count??'UNKNOWN')+' / '+String(preview.value.content?.analysis?.estimated_operations??'UNKNOWN')]
      ]}/><JsonDetails title="因子预览：来源、单位、窗口与预算" value={preview.value}/><button type="button" className="button primary" onClick={()=>void run(()=>write({path:'/research/features',body:featurePublication(body,preview,key),kind:'feature'}),'因子定义已发布为不可变版本。')}>确认预览并发布因子</button></>}
    </fieldset>
    <h3>按顺序选择已发布因子</h3><Info>加入顺序就是训练及推理列顺序；调整列序会产生新的 schema 身份。撤回阻止新使用，已引用的历史证据保留。</Info>
    <Table headers={['定义 / 版本','当前资格','操作']} rows={items(definitions.data).map(v=>[<span>{v.content?.name}<small>{v.id}</small></span>,<Badge value={v.status||'UNKNOWN'}/>,<div className="button-row"><button type="button" disabled={disabled||v.status==='WITHDRAWN'||order.includes(v.id)||order.length>=8} onClick={()=>changeOrder([...order,v.id])}>加入列序 {v.content?.name}</button><button type="button" disabled={disabled||v.status==='WITHDRAWN'} onClick={()=>void run(()=>write({path:'/research/features/'+v.id+'/withdraw',body:{},kind:'withdraw'}),'定义已撤回，历史引用保留。')}>撤回因子 {v.content?.name}</button></div>])} empty="尚无已发布因子"/>
    <ol aria-label="FeatureSet有序列">{order.map((id,i)=><li key={id}>{i+1}. {items(definitions.data).find(v=>v.id===id)?.content?.name || id} <code>{id}</code><button type="button" disabled={disabled||i===0} aria-label={'上移第'+(i+1)+'列'} onClick={()=>{const next=[...order];[next[i-1],next[i]]=[next[i],next[i-1]];changeOrder(next);}}>上移</button><button type="button" disabled={disabled} aria-label={'移除第'+(i+1)+'列'} onClick={()=>changeOrder(order.filter(v=>v!==id))}>移除</button></li>)}</ol>
    <button type="button" className="button secondary" disabled={disabled||!order.length} onClick={()=>void run(()=>inspect('set'),'FeatureSet 列序与预处理预览已返回。')}>预览有序 FeatureSet</button>
    {setPreviewResult?.inputKey===setKey&&<><JsonDetails title="FeatureSet 预览：有序列、schema 与预处理" value={setPreviewResult.value}/><button type="button" className="button primary" disabled={disabled} onClick={()=>void run(()=>write({path:'/research/feature-sets',body:featurePublication(setBody,setPreviewResult,setKey),kind:'set'}),'FeatureSet 已发布，并选入下方模型输入。')}>确认列序并发布 FeatureSet</button></>}
    {pending&&<Info warning>写入结果尚未确认，输入已锁定。先读取列表核对结果；重试沿用原请求与幂等键。<button type="button" disabled={busy} onClick={()=>{definitions.refresh();sets.refresh();}}>查询已发布对象</button><button type="button" disabled={busy} onClick={()=>void run(()=>write(pending),'原请求结果已确认。')}>按原请求确认结果</button></Info>}
    <Table headers={['FeatureSet 版本','当前资格','操作']} rows={items(sets.data).map(v=>[v.id,<Badge value={v.status||'UNKNOWN'}/>,<div className="button-row"><button type="button" disabled={disabled||v.status==='WITHDRAWN'} onClick={()=>onPublished(v.id)}>使用此 FeatureSet {v.id}</button><button type="button" disabled={disabled||v.status==='WITHDRAWN'} onClick={()=>void run(()=>write({path:'/research/feature-sets/'+v.id+'/withdraw',body:{},kind:'withdraw'}),'FeatureSet 已撤回，旧实验仍保留原身份。')}>撤回 FeatureSet {v.id}</button></div>])} empty="尚无已发布 FeatureSet"/>
    <JsonDetails title="最近发布或撤回结果" value={published}/>
  </Panel>;
}
