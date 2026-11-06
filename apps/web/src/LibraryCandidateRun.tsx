import { useEffect, useState } from 'react';
import { api, ApiError, TOKEN_KEY, useResource } from './api';
import type { Row } from './api';
import { ComparisonReport } from './ComparisonResearch';
import { Field, Info, JsonDetails, ResourceState, Table, useMutation } from './ui';

/** Only identities are prefilled. No inferred license, result, or approval. */
export function CandidateResult({link,report,disabled,onReview}:{link:Row;report:Row|null;disabled:boolean;onReview:(link:Row)=>void}) {
 const matches=Boolean(report && report.comparison_id===link.comparison_id && report.manifest_hash===link.comparison_manifest_sha256);
 return <><Info warning>运行完成不等于方法有效。运行前关联仍可能是历史事后研究，不是盲测或原论文复现；候选不会自动上线。</Info>
 {matches?<ComparisonReport value={report!}/>:<Info>尚无与当前关联身份一致的已发布报告；保留失败与证据不足，不生成成功占位结果。</Info>}
 <button type="button" disabled={disabled||!matches} onClick={()=>{if(!disabled&&matches)onReview(link);}}>带入此候选的人工审查草稿</button>
 <Info>只带入接入卡、比较和策略版本。请在下方核对风险、成本、证据等级与申请结果，再显式提交；所有者另行决定。</Info></>;
}

export function LibraryCandidateRun({itemId,disabled,onReview}:{itemId:string;disabled:boolean;onReview:(link:Row)=>void}) {
 const lineage=useResource(`/research-items/${itemId}/lineage`,4000),[selected,setSelected]=useState<Row|null>(null),[locked,setLocked]=useState(false);
 const link=selected;
 const current=(lineage.data?.experiment_links||[]).some((v:Row)=>v.id===link?.id);
 return <section aria-label="候选回测与人工审查衔接"><h3>候选 → 固定回测 → 评价 → 人工审查</h3>
 <Info>先在模型/组合工作台登记固定比较，再在本页“资料与真实实验配置关联”绑定接入卡。此处只执行已经绑定的可信本地组件，不下载或执行论文代码。</Info>
 <ResourceState resource={lineage}/><Field label="执行已关联候选"><select aria-label="执行已关联候选" disabled={disabled||locked} value={selected?.id||''} onChange={e=>setSelected((lineage.data?.experiment_links||[]).find((v:Row)=>v.id===e.target.value)||null)}><option value="">明确选择候选关联</option>{(lineage.data?.experiment_links||[]).map((v:Row)=><option key={v.id} value={v.id}>{v.integration_card_id} · {v.comparison_id}</option>)}</select></Field>
 {link&&<CandidateExecution key={link.id} link={link} onLock={setLocked} disabled={disabled||!current||Boolean(lineage.error)||lineage.data?.current_eligibility?.eligible!==true} onReview={onReview}/>}</section>;
}
function CandidateExecution({link,disabled,onReview,onLock}:{link:Row;disabled:boolean;onReview:(link:Row)=>void;onLock:(value:boolean)=>void}) {
 const path='/portfolio-comparisons/'+encodeURIComponent(link.comparison_id);
 const detail=useResource(path,2000),report=useResource(path+'/report',2000);
 const [pending,setPending]=useState<{identity:string}|null>(null),[jobId,setJobId]=useState(''),{busy,run}=useMutation();
 useEffect(()=>{onLock(busy||Boolean(pending));},[busy,pending,onLock]);
 const job=useResource(jobId?'/jobs/'+encodeURIComponent(jobId):null,2000);
 const blocked=disabled||Boolean(detail.error)||!detail.data||detail.data.id!==link.comparison_id||detail.data.content_sha256!==link.comparison_manifest_sha256||detail.data.reassessment?.new_runs_allowed===false;
 const execute=()=>void run(async()=>{const identity=pending?.identity??sessionStorage.getItem(TOKEN_KEY)??'';if(sessionStorage.getItem(TOKEN_KEY)!==identity)throw new Error('当前身份与原请求不一致；恢复原发起身份后再确认，禁止换身份重建请求。');try{const result=await api(path+'/runs','POST',{});setPending(null);setJobId(result.id);detail.refresh();report.refresh();return result;}catch(error){if(error instanceof ApiError&&error.idempotencyKey)setPending({identity});throw error;}},'候选比较请求已确认；请查看工程状态与独立研究结论。');
 return <><JsonDetails title="候选冻结关联与时点声明" value={link}/><ResourceState resource={detail}/>
 <button type="button" disabled={busy||blocked||Boolean(pending)} onClick={execute}>显式运行此候选的固定比较</button>
 {pending&&<Info warning>请求结果未知；不会更换幂等键盲目重做。<button type="button" disabled={busy} onClick={execute}>沿用原请求确认候选运行</button></Info>}
 <ResourceState resource={job}/>{job.data&&<JsonDetails title="候选工程任务（不代表有效性）" value={job.data}/>}
 <Table headers={['尝试','工程状态','错误']} rows={(detail.data?.attempts||[]).map((v:Row)=>[v.id||v.job_id,v.status,v.error?JSON.stringify(v.error):'—'])}/>
 <ResourceState resource={report} allow404/><CandidateResult link={link} report={report.error?null:report.data?.content||null} disabled={busy||Boolean(pending)||blocked} onReview={onReview}/></>;
}
