import { useState } from 'react';
import { api, ApiError, items, useResource } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, ResourceState, Submit, Table, useMutation } from './ui';

export const dailyConfigurationFields=[['fee_model','费用模型','legacy_fixed_v1 / cn_a_history_v1'],['transfer_fee_treatment','过户费处理','separate / included_in_commission'],['strategy','基线策略','momentum / equal_weight / cash'],['initial_cash','初始研究资金','人民币元'],['lookback','动量回看','交易日'],['top_n','最多持仓证券数','只'],['holding_days','持有期限','交易日'],['stop_loss','止损比例','0.08 = 8%'],['commission_rate','佣金率','比例'],['minimum_commission','最低佣金','人民币元'],['stamp_tax','旧模式卖出印花税率','版本化模式忽略此兼容占位值'],['slippage_bps','滑点','基点'],['train_ratio','描述性前段占比','比例'],['max_participation','最大成交参与率','股数比例'],['annualization_days','年化交易日数','交易日 / 年']];
const initial={fee_model:'legacy_fixed_v1',transfer_fee_treatment:'separate',strategy:'momentum',initial_cash:'100000.00',lookback:'5',top_n:'2',holding_days:'5',stop_loss:'0.08',commission_rate:'0.0003',minimum_commission:'5.00',stamp_tax:'0.0005',slippage_bps:'5',train_ratio:'0.6',max_participation:'0.01',annualization_days:'252'};
type Pending={path:string;method:string;body:Row;kind:'draft'|'publish'};
export function ResearchConfig() {
  const drafts=useResource('/research-configs/drafts'),versions=useResource('/research-configs/versions');
  const [draft,setDraft]=useState<Row | null>(null),[name,setName]=useState('日线研究参数'),[raw,setRaw]=useState<Record<string,string>>(initial),[base,setBase]=useState(''),[dirty,setDirty]=useState(true),[preview,setPreview]=useState<Row | null>(null),[published,setPublished]=useState<Row | null>(null),[pending,setPending]=useState<Pending | null>(null);
  const {busy,run}=useMutation();
  function edit(){setDirty(true);setPreview(null);}
  function load(item:Row){setDraft(item);setName(item.name);setRaw({...initial,...item.raw_input});setBase(item.base_version_id || '');setDirty(false);setPreview(null);}
  async function write(request:Pending){
    try {const result=await api(request.path,request.method,request.body);setPending(null);setPreview(null);drafts.refresh();
      if(request.kind==='draft')load(result);else{setPublished(result);versions.refresh();setDraft(null);setBase(result.id);setDirty(true);}return result;
    }catch(error){if(error instanceof ApiError && error.idempotencyKey)setPending(request);throw error;}
  }
  return <Panel title="日线研究配置" subtitle="保存草稿 → 核对原始值、解析值与差异 → 明确发布不可变版本">
    <Info warning>仅覆盖日线基线、组合和研究成本；不覆盖模型、数据处理、实时风控或预算配置。示例值需自行核对，不授予实盘或资金权限。已创建实验不会跟随新版本改变。</Info>
    <ResourceState resource={drafts}/><ResourceState resource={versions}/>
    <Field label="读取配置草稿" hint="选择会替换本地尚未保存的输入；冲突后请明确重读并手动应用变更。"><select value={draft?.id || ''} disabled={busy || Boolean(pending)} onChange={e=>{const item=items(drafts.data).find(x=>x.id===e.target.value);if(item)load(item);else{setDraft(null);edit();}}}><option value="">新建草稿</option>{items(drafts.data).map(d=><option key={d.id} value={d.id}>{d.name} · 版本 {d.version}</option>)}</select></Field>
    {draft && <button className="button secondary compact" disabled={busy || Boolean(pending)} onClick={()=>void run(async()=>{const result=await api('/research-configs/drafts/'+draft.id);load(result);drafts.refresh();},'已明确重读草稿，请重新核对输入。')}>重新读取配置草稿（替换本地输入）</button>}
    <form onSubmit={e=>{e.preventDefault();void run(()=>write({path:draft?'/research-configs/drafts/'+draft.id:'/research-configs/drafts',method:draft?'PUT':'POST',body:{name,raw_input:raw,base_version_id:base || null,...(draft?{expected_version:draft.version}:{})},kind:'draft'}),'草稿已校验保存，尚未发布。');}}>
      <fieldset disabled={busy || Boolean(pending)}><legend>原始参数（保留输入文本）</legend><Field label="配置草稿名称"><input required value={name} onChange={e=>{setName(e.target.value);edit();}}/></Field><div className="form-grid three">{dailyConfigurationFields.map(([key,title,unit])=><Field key={key} label={'配置 · '+title} hint={unit}>{key==='fee_model'?<select value={raw[key]} onChange={e=>{setRaw({...raw,fee_model:e.target.value,stamp_tax:'0.0005',transfer_fee_treatment:'separate'});edit();}}><option value="legacy_fixed_v1">旧固定费率（无过户费）</option><option value="cn_a_history_v1">历史税费 v1（2015-08-01—2026-11-06）</option></select>:key==='transfer_fee_treatment'?<select value={raw[key]} disabled={raw.fee_model!=='cn_a_history_v1'} onChange={e=>{setRaw({...raw,[key]:e.target.value});edit();}}><option value="separate">佣金外另收</option><option value="included_in_commission">佣金已含过户费</option></select>:key==='strategy'?<select value={raw[key]} onChange={e=>{setRaw({...raw,[key]:e.target.value});edit();}}><option value="momentum">动量基线</option><option value="equal_weight">等权基线</option><option value="cash">现金基线</option></select>:<input required disabled={key==='stamp_tax' && raw.fee_model==='cn_a_history_v1'} value={raw[key]} inputMode="decimal" onChange={e=>{setRaw({...raw,[key]:e.target.value});edit();}}/>}</Field>)}</div></fieldset>
      <Submit busy={busy || Boolean(pending)}>保存并校验草稿</Submit>
    </form>
    {pending && <Info warning>写入结果未知，输入已锁定；只能沿用原请求查询。<button className="button secondary compact" disabled={busy} onClick={()=>void run(()=>write(pending),'原请求结果已确认，请核对草稿或版本。')}>按原请求重试</button></Info>}
    {draft && <div className="button-row"><Badge value={'草稿版本 '+draft.version}/><button className="button secondary" disabled={busy || dirty || Boolean(pending)} onClick={()=>void run(async()=>{const result=await api('/research-configs/drafts/'+draft.id+'/preview');setPreview(result);return result;},'差异预览已读取，请逐项核对再发布。')}>预览配置差异</button></div>}
    {preview && <><Table headers={['参数','单位','原始输入','解析值','基准版本值','差异']} rows={preview.diff.map((row:Row)=>[dailyConfigurationFields.find(x=>x[0]===row.field)?.[1] || row.field,row.unit,row.raw_input,String(row.parsed),row.previous===null?'无基准':String(row.previous),row.changed?'已改变':'相同'])}/><button className="button primary" disabled={busy || dirty || Boolean(pending)} onClick={()=>void run(()=>write({path:'/research-configs/drafts/'+preview.draft.id+'/publish',method:'POST',body:{expected_version:preview.draft.version,preview_sha256:preview.preview_sha256},kind:'publish'}),'配置已发布为新版本；旧实验未改变。')}>确认差异并发布配置</button></>}
    {published && <Info>本次发布版本：{published.id}；可在创建实验时明确选择。</Info>}
    <h3 className="subheading">已发布配置与回退起点</h3><Table headers={['名称 / 版本','费用口径','发布人','操作']} rows={items(versions.data).map(version=>[<span>{version.name}<small>{version.id}</small></span>,`佣金 ${version.parsed.commission_rate} / 最低 ${version.parsed.minimum_commission} 元`,version.published_by,<button className="text-button" disabled={busy || Boolean(pending)} onClick={()=>{setDraft(null);setName(version.name+' · 回退草稿');setRaw({...initial,...version.raw_input});setBase(version.id);edit();}}>以此版本创建回退草稿</button>])} empty="尚无已发布配置"/>
    {base && <p className="muted-note">差异基准：{base}。回退也需保存、预览并发布新版本，不覆盖旧配置。</p>}
    <JsonDetails title="本次发布的原始输入、解析值与摘要" value={published}/>
  </Panel>;
}
