import { useRef, useState } from 'react';
import { api, ApiError, download, items, useResource } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, ResourceState, Table, useMutation } from './ui';
import { changeBody, changeVerificationBody, publicationBody } from './changeControl';
import type { ChangeDraft } from './changeControl';
const show=(v:unknown):string=>v==null?'UNKNOWN':typeof v==='object'?JSON.stringify(v):String(v);
export function ChangeImpact({value}:{value:Row}) {
  const c=value.classification||{},impact=value.impact||{},plan=value.plan||{};
  return <section aria-label="变更影响与再验证要求"><h3>服务端解析的实际差异</h3><p>分类：{(c.categories||[]).join(' / ')} · <Badge value={plan.status}/></p>
    <Table headers={['字段','原值','新值','类别']} rows={(c.differences||[]).map((v:Row)=>[v.path,show(v.before),show(v.after),v.classification])}/>
    <h3>依赖影响范围</h3><Table headers={['对象类型','对象 ID','固定摘要']} rows={(impact.affected||[]).map((v:Row)=>[v.type,v.id,v.sha256])}/>
    <Info warning>未知或扫描不完整会阻断执行和生效。{[...(c.blockers||[]),...(impact.blockers||[]),...(plan.blockers||[])].join('；')||'本预览未报告阻断；仍需明确提交与核验当前资格。'}</Info>
    <h3>要求的证据</h3><ul>{(plan.requirements||[]).map((v:string)=><li key={v}>{v}</li>)}</ul>
    <Table headers={['再验证对象','要求','作用域']} rows={(plan.objects||[]).map((v:Row)=>[show(v.object),(v.required_evidence||[]).join('；'),v.scope])}/>
    <Info>保留原观察与历史结果；新增真实前向观察日为 0。计划本身不授权执行、晋级或交易。</Info><JsonDetails title="完整解析来源、依赖和计划" value={value}/>
  </section>;
}
export function ChangeControl(){
  const versions=useResource('/research-strategy-versions'),list=useResource('/change-controls'),access=useResource('/first-trial/status');
  const [draft,setDraft]=useState<ChangeDraft>({before:'',kind:'DISPLAY',title:'',feeBasis:'BEFORE_FEES_DIAGNOSTIC',family:'WALKFORWARD',source:'',reason:''});
  const [preview,setPreview]=useState<{body:Row;value:Row}|null>(null),[confirmed,setConfirmed]=useState(false),[selected,setSelected]=useState(''),[baseline,setBaseline]=useState<Row|null>(null),[reason,setReason]=useState(''),[action,setAction]=useState('APPLY_DISPLAY'),[pending,setPending]=useState<Row|null>(null),[exported,setExported]=useState<Row|null>(null),[file,setFile]=useState<Row|null>(null),[anchor,setAnchor]=useState(''),[verification,setVerification]=useState<Row|null>(null);
  const detail=useResource(selected?'/change-controls/'+selected:null),{busy,run}=useMutation(),revision=useRef(0),owner=access.data?.role==='owner',locked=busy||!!pending;
  function edit(p:Partial<ChangeDraft>){revision.current++;setDraft({...draft,...p});setPreview(null);setConfirmed(false);}
  function select(id:string){setSelected(id);setBaseline(null);setExported(null);setReason('');}
  async function write(path:string,body:Row,kind:string){
    try{const v=await api(path,'POST',body);setPending(null);setBaseline(null);list.refresh();detail.refresh();if(kind==='create'){select(v.id);setPreview(null);setConfirmed(false);}if(kind==='verify')setVerification(v);return v;}
    catch(e){if(e instanceof ApiError&&e.idempotencyKey)setPending({path,body,kind});if(e instanceof ApiError&&e.status===409){setBaseline(null);setPreview(null);setConfirmed(false);detail.refresh();}throw e;}
  }
  const value=detail.data,content=value?.request?.content?.preview;
  const blocked=Boolean(content?.classification?.blocked||content?.impact?.blocked||content?.plan?.status==='BLOCKED');
  return <><Panel title="研究变更控制" subtitle="从已登记版本出发，先核对差异与再验证要求，再明确执行和决定有限研究用途">
    <Info warning>仅覆盖当前支持的开发期研究链。文案、报告费用口径和新候选决策分别记录；不修改旧数值、不继承真实观察天数，不批准影子、资金、实盘或现有 worker 权限。</Info>
    <ResourceState resource={versions}/><ResourceState resource={access}/><ResourceState resource={list}/>
    {pending&&<Info warning>写入结果未知，原请求已冻结。先查询已保存对象与历史，再沿原请求重试。<button disabled={busy} onClick={()=>{list.refresh();detail.refresh();}}>查询变更写入状态</button><button disabled={busy||!owner} onClick={()=>void run(()=>write(pending.path,pending.body,pending.kind),'原请求结果已确认。')}>沿原请求重试变更</button></Info>}
    <form onSubmit={e=>{e.preventDefault();setPreview(null);setConfirmed(false);const token=++revision.current,body=changeBody(draft);void run(async()=>{const v=await api('/change-controls/preview','POST',body);if(token!==revision.current)throw Error('预览期间输入已改变，请重新预览。');setPreview({body,value:v});},'变更预览已返回，尚未保存或执行。');}}>
      <fieldset disabled={locked||!owner}><legend>变更提案</legend>
        <Field label="变更前已登记策略版本"><select aria-label="变更前已登记策略版本" required value={draft.before} onChange={e=>edit({before:e.target.value})}><option value="">明确选择已登记版本</option>{items(versions.data).map(v=><option key={v.id} value={v.id}>{v.id} · {v.content?.manifest?.family} / {v.content?.manifest?.source_id}</option>)}</select></Field>
        <Field label="变更类型"><select aria-label="变更类型" value={draft.kind} onChange={e=>edit({kind:e.target.value as ChangeDraft['kind']})}><option value="DISPLAY">文案修订</option><option value="CALCULATION">报告费用计算口径</option><option value="DECISION">新候选退出或决策</option></select></Field>
        {draft.kind==='DISPLAY'&&<Field label="修订后研究标题"><input required maxLength={300} aria-label="修订后研究标题" value={draft.title} onChange={e=>edit({title:e.target.value})}/></Field>}
        {draft.kind==='CALCULATION'&&<><Field label="变更后报告费用口径"><select aria-label="变更后报告费用口径" value={draft.feeBasis} onChange={e=>edit({feeBasis:e.target.value})}><option value="AFTER_COST">正式成本后收益</option><option value="BEFORE_FEES_DIAGNOSTIC">税费前诊断（非无成本反事实）</option></select></Field><Info>只对已支持的报告费用口径执行固定输入重算；不将任意实现变化声明为已验证修复。</Info></>}
        {draft.kind==='DECISION'&&<><Field label="新候选家族"><select aria-label="新候选家族" value={draft.family} onChange={e=>edit({family:e.target.value})}>{['WALKFORWARD','MODEL','COMPARISON'].map(f=><option key={f}>{f}</option>)}</select></Field><Field label="新候选来源对象 ID" hint="先在原研究入口登记新候选；此处引用真实不可变对象，不能提交自报差异。"><input required aria-label="新候选来源对象 ID" value={draft.source} onChange={e=>edit({source:e.target.value})}/></Field></>}
        <Field label="变更提案理由"><textarea required minLength={3} maxLength={1000} aria-label="变更提案理由" value={draft.reason} onChange={e=>edit({reason:e.target.value})}/></Field><button type="submit">预览实际变更与依赖</button>
      </fieldset>
    </form>
    {preview&&<><ChangeImpact value={preview.value}/><label><input type="checkbox" aria-label="确认变更预览与再验证要求" disabled={locked||!owner} checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>确认当前预览；保存提案不代表批准</label><button disabled={locked||!owner||!confirmed} onClick={()=>void run(()=>write('/change-controls',publicationBody(changeBody(draft),preview),'create'),'变更提案已固定，尚未执行再验证。')}>保存固定变更提案</button></>}
  </Panel><Panel title="变更执行与历史" subtitle="明确核对最新基线；冲突后重新读取，不自动合并审批">
    <Field label="读取变更提案"><select aria-label="读取变更提案" disabled={locked} value={selected} onChange={e=>select(e.target.value)}><option value="">选择已保存提案</option>{items(list.data).map(v=><option key={v.id} value={v.id}>{v.id}</option>)}</select></Field><ResourceState resource={detail}/>
    {value&&<><p>状态 <Badge value={value.status}/></p><Info>当前资格：{show(value.current_eligibility)}</Info>{content&&<ChangeImpact value={content}/>}
      <button disabled={locked||!owner} onClick={()=>void run(async()=>{const v=await api('/change-controls/'+selected);setBaseline(v);return v;},'最新头与计划已固定，请核对后执行。')}>核对最新变更基线</button>
      <Info>已核对头：{baseline?show(baseline.head_sha256):'未核对'}。执行只运行本提案支持的开发期重算或引用实际证据，不代表全项目验收。</Info>
      <button disabled={locked||!owner||!baseline||blocked||content?.journey==='DISPLAY_REVISION'} onClick={()=>void run(()=>write('/change-controls/'+selected+'/revalidate',{expected_head_sha256:baseline!.head_sha256,expected_plan_sha256:baseline!.request.content.preview.plan.sha256},'execute'),'再验证已返回，请检查实际证据与阻断。')}>明确执行变更再验证</button>
      <Table headers={['再验证记录','结果','实际执行 / 引用']} rows={(value.evidence||[]).map((e:Row)=>[e.id,show(e.content?.status),show(e.content?.result?.kind??e.content?.kind)])}/>{(value.evidence||[]).map((e:Row)=>e.content?.result?.numeric_difference&&<section key={e.id} aria-label="报告费用口径实际数值差异"><h3>固定输入报告数值差异</h3><Table headers={['口径','原报告','修正后报告']} rows={Object.keys(e.content.result.numeric_difference.before||{}).map(k=>[k,show(e.content.result.numeric_difference.before[k]),show(e.content.result.numeric_difference.after?.[k])])}/></section>)}<JsonDetails title="实际再验证证据" value={value.evidence}/>
      <form onSubmit={e=>{e.preventDefault();void run(()=>write('/change-controls/'+selected+'/decisions',{expected_head_sha256:baseline!.head_sha256,action,reason},'decision'),'研究变更决定已追加，原历史和实盘关闭状态保留。');}}><fieldset disabled={locked||!owner}><Field label="变更研究决定"><select aria-label="变更研究决定" value={action} onChange={e=>setAction(e.target.value)}><option value="APPLY_DISPLAY">应用文案修订</option><option value="APPROVE_DEVELOPMENT">批准有限开发期研究使用</option><option value="SUSPEND">撤销当前研究使用资格</option></select></Field><Field label="变更决定理由"><textarea required minLength={3} maxLength={1000} aria-label="变更决定理由" value={reason} onChange={e=>setReason(e.target.value)}/></Field><button disabled={!baseline||(blocked&&action!=='SUSPEND')} type="submit">追加变更研究决定</button></fieldset></form>
      <Table headers={['事件','动作','理由','时间']} rows={(value.events||[]).map((e:Row)=>{const c=e.content||e;return[e.id,show(c.action),show(c.reason??c.data?.reason),show(c.created_at)];})}/><JsonDetails title="完整变更历史" value={value}/>
      <button disabled={locked} onClick={()=>void run(async()=>{const v=await api('/change-controls/'+selected+'/bundle');setExported(v);download(selected+'-changecontrol.json',JSON.stringify(v,null,2));return v;},'固定变更包已下载，请独立保存认证导出摘要。')}>导出固定变更复核包</button>{exported&&<Info>独立保存变更 SHA256：<code>{show(exported.expected_sha256)}</code></Info>}
    </>}
  </Panel><Panel title="离线变更复核" subtitle="可信摘要必须独立输入；核查历史不恢复当前权限">
    <form onSubmit={e=>{e.preventDefault();if(file)void run(()=>write('/change-controls/verify',changeVerificationBody(file,anchor),'verify'),'变更复核完成，结果不授予运行权限。');}}><fieldset disabled={locked||!owner}><Field label="变更复核包文件"><input type="file" aria-label="变更复核包文件" accept=".json,application/json" required onChange={e=>{setFile(null);setVerification(null);const f=e.target.files?.[0];if(f)void run(async()=>{if(f.size>16777216)throw Error('复核文件超过16 MiB，未读取。');const v=JSON.parse(await f.text());if(!v?.snapshot)throw Error('缺少 snapshot。');setFile(v);},'已读取文件，请输入独立摘要。');}}/></Field><Field label="独立保存的变更 SHA256"><input aria-label="独立保存的变更 SHA256" required pattern="[a-f0-9]{64}" value={anchor} onChange={e=>{setAnchor(e.target.value);setVerification(null);}}/></Field><button disabled={!file} type="submit">执行离线变更复核</button></fieldset></form>{verification&&<><p role="status">变更复核：{show(verification.status)}</p><JsonDetails title="离线变更复核结果" value={verification}/></>}
  </Panel></>;
}
