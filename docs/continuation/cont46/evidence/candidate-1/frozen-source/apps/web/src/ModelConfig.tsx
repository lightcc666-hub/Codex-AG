import { useState } from 'react';
import { api, ApiError, items, useResource } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, ResourceState, Submit, Table, useMutation } from './ui';

export const modelConfigurationFields=[['factors','预审因子','逗号分隔：momentum,volatility,volume_ratio,intraday_return,range_ratio'],['lookback','因子回看','快照交易日'],['horizon','预测期','交易日'],['candidate_alphas','候选 alpha','逗号分隔有限网格，例如 0.1,1,10'],['max_rows','输入行上限','行，最多 20000'],['max_seconds','墙钟时间上限','秒，最多 30']];
const initial={factors:'momentum,volatility',lookback:'5',horizon:'1',candidate_alphas:'0.1,1,10',max_rows:'20000',max_seconds:'30'};
type Pending={path:string;method:string;body:Row;kind:'draft'|'publish'};
export function ModelConfig() {
  const drafts=useResource('/model-configs/drafts'),versions=useResource('/model-configs/versions');
  const [draft,setDraft]=useState<Row | null>(null),[name,setName]=useState('本地模型参数'),[raw,setRaw]=useState<Record<string,string>>(initial),[base,setBase]=useState(''),[dirty,setDirty]=useState(true),[preview,setPreview]=useState<Row | null>(null),[published,setPublished]=useState<Row | null>(null),[pending,setPending]=useState<Pending | null>(null);
  const {busy,run}=useMutation();
  function edit(){setDirty(true);setPreview(null);}
  function load(item:Row){setDraft(item);setName(item.name);setRaw(item.raw_input);setBase(item.base_version_id || '');setDirty(false);setPreview(null);}
  async function write(request:Pending){
    try {const result=await api(request.path,request.method,request.body);setPending(null);setPreview(null);drafts.refresh();
      if(request.kind==='draft')load(result);else{setPublished(result);versions.refresh();setDraft(null);setBase(result.id);setDirty(true);}return result;
    }catch(error){if(error instanceof ApiError && error.idempotencyKey)setPending(request);throw error;}
  }
  return <Panel title="本地模型配置" subtitle="保存草稿 → 核对原始值、解析值与差异 → 明确发布不可变版本">
    <Info warning>仅覆盖本地预审岭回归；不覆盖外部模型、数据处理或实时风控。已创建实验不随新版本改变。外部 API 调用费为已知零，本地资源总成本未知；运行还受独立预算政策约束。</Info>
    <ResourceState resource={drafts}/><ResourceState resource={versions}/>
    <Field label="读取模型配置草稿" hint="选择会替换本地尚未保存的输入；冲突后请明确重读并手动应用变更。"><select value={draft?.id || ''} disabled={busy || Boolean(pending)} onChange={e=>{const item=items(drafts.data).find(x=>x.id===e.target.value);if(item)load(item);else{setDraft(null);edit();}}}><option value="">新建草稿</option>{items(drafts.data).map(d=><option key={d.id} value={d.id}>{d.name} · 版本 {d.version}</option>)}</select></Field>
    {draft && <button className="button secondary compact" disabled={busy || Boolean(pending)} onClick={()=>void run(async()=>{const result=await api('/model-configs/drafts/'+draft.id);load(result);drafts.refresh();},'已明确重读草稿，请重新核对输入。')}>重新读取模型配置草稿（替换本地输入）</button>}
    <form onSubmit={e=>{e.preventDefault();void run(()=>write({path:draft?'/model-configs/drafts/'+draft.id:'/model-configs/drafts',method:draft?'PUT':'POST',body:{name,raw_input:raw,base_version_id:base || null,...(draft?{expected_version:draft.version}:{})},kind:'draft'}),'草稿已校验保存，尚未发布。');}}>
      <fieldset disabled={busy || Boolean(pending)}><legend>原始参数（保留输入文本）</legend><Field label="模型配置草稿名称"><input required value={name} onChange={e=>{setName(e.target.value);edit();}}/></Field><div className="form-grid three">{modelConfigurationFields.map(([key,title,unit])=><Field key={key} label={'模型参数 · '+title} hint={unit}><input required value={raw[key]} onChange={e=>{setRaw({...raw,[key]:e.target.value});edit();}}/></Field>)}</div></fieldset>
      <Submit busy={busy || Boolean(pending)}>保存并校验模型草稿</Submit>
    </form>
    {pending && <Info warning>写入结果未知，输入已锁定；只能沿用原请求查询。<button className="button secondary compact" disabled={busy} onClick={()=>void run(()=>write(pending),'原请求结果已确认，请核对草稿或版本。')}>按原请求重试</button></Info>}
    {draft && <div className="button-row"><Badge value={'草稿版本 '+draft.version}/><button className="button secondary" disabled={busy || dirty || Boolean(pending)} onClick={()=>void run(async()=>{const result=await api('/model-configs/drafts/'+draft.id+'/preview');setPreview(result);return result;},'差异预览已读取，请逐项核对再发布。')}>预览模型参数差异</button></div>}
    {preview && <><Table headers={['参数','单位','原始输入','解析值','基准版本值','差异']} rows={preview.diff.map((row:Row)=>[modelConfigurationFields.find(x=>x[0]===row.field)?.[1] || row.field,row.unit,row.raw_input,String(row.parsed),row.previous===null?'无基准':String(row.previous),row.changed?'已改变':'相同'])}/><button className="button primary" disabled={busy || dirty || Boolean(pending)} onClick={()=>void run(()=>write({path:'/model-configs/drafts/'+preview.draft.id+'/publish',method:'POST',body:{expected_version:preview.draft.version,preview_sha256:preview.preview_sha256},kind:'publish'}),'配置已发布为新版本；旧实验未改变。')}>确认差异并发布模型配置</button></>}
    {published && <Info>本次发布版本：{published.id}；可在创建实验时明确选择。</Info>}
    <h3 className="subheading">已发布配置与回退起点</h3><Table headers={['名称 / 版本','冻结参数','发布人','操作']} rows={items(versions.data).map(version=>[<span>{version.name}<small>{version.id}</small></span>,`回看 ${version.parsed.lookback} / 预测 ${version.parsed.horizon} / ${version.parsed.max_rows} 行 / ${version.parsed.max_seconds} 秒`,version.published_by,<button className="text-button" disabled={busy || Boolean(pending)} onClick={()=>{setDraft(null);setName(version.name+' · 回退草稿');setRaw(version.raw_input);setBase(version.id);edit();}}>以此模型版本创建回退草稿</button>])} empty="尚无已发布配置"/>
    {base && <p className="muted-note">差异基准：{base}。回退也需保存、预览并发布新版本，不覆盖旧配置。</p>}
    <JsonDetails title="本次发布的原始输入、解析值与摘要" value={published}/>
  </Panel>;
}
