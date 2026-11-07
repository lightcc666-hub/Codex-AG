import {useEffect,useRef,useState} from 'react';
import {api,ApiError,errorDescription,hasPendingWrite,items,TOKEN_KEY,useResource} from './api';
import type {Row} from './api';
import {Field,Info,JsonDetails,Panel,ResourceState,Table} from './ui';

type Props={disabled:boolean;onActiveChange:(active:boolean)=>void;onReady:(binding:Row)=>void;onDay:(day:string)=>void};
export function ShadowDemo({disabled,onActiveChange,onReady,onDay}:Props){
 const list=useResource('/shadow-demos',5000),[selected,setSelected]=useState('');
 const detail=useResource(selected?'/shadow-demos/'+selected:null,3000);
 const [name,setName]=useState('我的合成逐日入门'),[cash,setCash]=useState('100000.00'),[holding,setHolding]=useState('3');
 const [preview,setPreview]=useState<Row|null>(null),[confirmed,setConfirmed]=useState(false),[bindingConsent,setBindingConsent]=useState(false);
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[pending,setPending]=useState<Row|null>(null);
 const lock=useRef(false),epoch=useRef(0),previewIdentity=useRef(''),bindingIdentity=useRef('');useEffect(()=>()=>{epoch.current++;onActiveChange(false);},[]);
 useEffect(()=>{onActiveChange(busy||!!pending);},[busy,pending]);
 const d=detail.data?.id===selected?detail.data:null,owner=list.data?.role==='owner',locked=disabled||busy||!!pending;
 function invalidate(){setPreview(null);setConfirmed(false);previewIdentity.current='';}
 async function command(path:string,body:Row,action:string,retry=false){
  if(disabled||lock.current||!owner||(!retry&&pending))return;
  const identity=sessionStorage.getItem(TOKEN_KEY)||'',turn=epoch.current;
  if(!identity||retry&&identity!==pending?.identity||action==='register'&&identity!==previewIdentity.current&&!retry){setMessage('连接身份已变化，请重查原记录；未发送请求。');return;}
  if(action==='bind'&&!retry&&bindingIdentity.current!==JSON.stringify([identity,selected,d?.content.preview_sha256,d?.model.id])){setBindingConsent(false);bindingIdentity.current='';setMessage('模拟账户确认的身份或演示版本已变化，请重查并重新确认；未发送请求。');return;}
  lock.current=true;setBusy(true);onActiveChange(true);setMessage('');
  try{
   if(!retry&&await hasPendingWrite(path))throw new ApiError('该入口已有未确认请求，请核对原记录，不创建替代任务。',409,'REQUEST_OUTCOME_UNKNOWN');
   if(turn!==epoch.current||identity!==(sessionStorage.getItem(TOKEN_KEY)||''))throw Error('页面或连接身份已变化，未发送请求。');
   const value=await api(path,'POST',body);
   if(turn!==epoch.current)return;
   setPending(null);
   if(identity!==(sessionStorage.getItem(TOKEN_KEY)||'')){invalidate();setBindingConsent(false);bindingIdentity.current='';setMessage('原请求已返回，但连接身份已变化；保留服务端记录，请重新读取，不带入旧身份结果。');return;}
   if(action==='preview'){setPreview(value);setConfirmed(false);previewIdentity.current=identity;}
   if(action==='register'){setSelected(value.id);invalidate();setBindingConsent(false);}
   if(action==='bind'){onReady(value.binding);setBindingConsent(false);}
   detail.refresh();list.refresh();
   setMessage(action==='preview'?'预览完成，尚未创建材料或训练。':action==='register'?'材料与待训练模型已准备；尚未训练、创建模拟账户或运行。':action==='train'?'训练请求已提交，请查看原模型状态；不会自动模拟。':action==='bind'?'独立合成账户与策略已准备；已带入下方逐日页面，尚未运行。':'原请求已核对。');
  }catch(e){if(turn===epoch.current){if(e instanceof ApiError&&e.idempotencyKey)setPending({path,body,action,identity});setMessage(errorDescription(e));}}
  finally{lock.current=false;if(turn===epoch.current)setBusy(false);}
 }
 const confirmation=d?{...d.content.config,expected_preview_sha256:d.content.preview_sha256,confirm_synthetic:true}:null;
 return <Panel title="合成逐日入门：免手写日历与组合材料" subtitle="准备 → 明确训练 → 明确绑定 → 手动逐日运行与报告">
 <Info warning>仅供熟悉操作：80个虚构工作日、3只示例证券，日历、状态、涨跌停、费用、无公司行为及无外部资金流均为自编假设，不是真实市场事实或数据许可。前60日用于模型研究，末3日用于合成历史补跑；不构成盲测或收益保证，真实有效日为0。Windows完整工作台仍关闭。</Info>
 <ResourceState resource={list}/>{list.data?.compute?.session_synthetic_selectable!==true&&<Info warning>持续监督模拟条件尚未满足：{(list.data?.compute?.blocked_reasons||['状态未加载']).join('、')}。可准备材料；绑定须由Linux受管工作台验证，不自动迁移旧目录。</Info>}{!owner&&<Info warning>创建和训练引导需要所有者身份；这里不会改变权限。已有记录仍可按后端权限查看。</Info>}
 <fieldset disabled={locked||!owner}><legend>1. 预览示例假设</legend>
 <Field label="合成入门名称"><input aria-label="合成入门名称" maxLength={80} value={name} onChange={e=>{setName(e.target.value);invalidate();}}/></Field>
 <Field label="入门模拟现金（元）"><input aria-label="入门模拟现金（元）" value={cash} onChange={e=>{setCash(e.target.value);invalidate();}}/></Field>
 <Field label="入门最大持有会话"><input aria-label="入门最大持有会话" type="number" min="1" max="20" value={holding} onChange={e=>{setHolding(e.target.value);invalidate();}}/></Field>
 <button onClick={()=>{invalidate();void command('/shadow-demos/preview',{name,cash_cny:cash,max_holding_sessions:Number(holding)},'preview');}}>预览合成入门材料</button>
 {preview&&<><DemoSummary value={preview}/><label><input aria-label="确认入门全部合成假设" type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>我确认这只是自编合成演示，采用上述固定材料和费用假设</label><button disabled={!confirmed} onClick={()=>void command('/shadow-demos/register',{...preview.config,expected_preview_sha256:preview.preview_sha256,confirm_synthetic:true},'register')}>准备合成材料与模型（不训练）</button><button onClick={invalidate}>取消准备</button></>}
 </fieldset>
 <Field label="已有合成入门记录"><select aria-label="已有合成入门记录" disabled={locked} value={selected} onChange={e=>{setSelected(e.target.value);setBindingConsent(false);bindingIdentity.current='';}}><option value="">选择已有记录，刷新不会创建或运行</option>{items(list.data).map(v=><option key={v.id} value={v.id}>{v.content.config.name} · {v.id}</option>)}</select></Field>
 <button disabled={busy} onClick={()=>{list.refresh();detail.refresh();}}>刷新入门与训练状态</button><ResourceState resource={detail}/>
 {d&&<><Info>模型状态：{d.model.status}；准备版本：{d.id}。训练使用原持久队列，需要研究worker在线；失败或取消保留原任务，请在模型研究页核查，不自动重建。</Info><a href={'#research?id='+encodeURIComponent(d.model.id)}>查看原模型与训练证据</a>
 {d.source_block&&<Info warning>来源已阻断，不允许新增训练或绑定；历史结果保留。{errorDescription(new Error(d.source_block.message||d.source_block.code||'来源不可用'))}</Info>}
 <button disabled={locked||!owner||!!d.source_block||d.model.status!=='DRAFT'||!!d.model.job_id} onClick={()=>void command('/model-experiments/'+d.model.id+'/runs',{},'train')}>明确启动入门模型训练</button>
 {!d.binding&&<><Info>训练完成后，下步将创建全新BACKFILL合成账户、冻结固定版本、登记合成观察。采用Linux持续监督计算；不接真实账户、不重置旧账户、不启动定时器。登记后仍需在下方逐日页面明确执行。</Info><label><input aria-label="确认创建独立入门模拟账户" disabled={locked||!owner||!!d.source_block||d.model.status!=='COMPLETED'||list.data?.compute?.session_synthetic_selectable!==true} type="checkbox" checked={bindingConsent} onChange={e=>{setBindingConsent(e.target.checked);bindingIdentity.current=e.target.checked?JSON.stringify([sessionStorage.getItem(TOKEN_KEY)||'',selected,d.content.preview_sha256,d.model.id]):'';}}/>确认创建独立合成账户与持续监督策略，不自动运行</label><button disabled={locked||!owner||!!d.source_block||!bindingConsent||d.model.status!=='COMPLETED'||list.data?.compute?.session_synthetic_selectable!==true} onClick={()=>void command('/shadow-demos/'+d.id+'/bind',confirmation!,'bind')}>准备独立模拟策略（不运行）</button></>}
 {d.binding&&<><Info>已绑定账户 {d.binding.account_id}。重复读取或准备不会新建账户、重置现金或恢复未决任务；所有运行仍须通过后端守卫。</Info><button disabled={locked} onClick={()=>onReady(d.binding)}>带入已有模拟账户与策略</button><Info>按日期顺序带入下方日期，分别点击“执行影子交易日”和“生成影子周期报告”；带入日期本身不发送写请求。</Info>{d.content.summary.daily_dates.map((day:string)=><button key={day} disabled={locked} onClick={()=>{onReady(d.binding);onDay(day);}}>带入合成日 {day}</button>)}</>}
 <JsonDetails title="本次合成入门固定版本和状态" value={d}/></>}
 {pending&&<Info warning>原请求结果未确认。先刷新已有记录；重试只沿用原身份、正文和幂等键。<button disabled={busy||disabled||!owner} onClick={()=>void command(pending.path,pending.body,pending.action,true)}>核对重试原入门请求</button></Info>}
 {message&&<div role="status">{message}</div>}
 </Panel>;
}

export function DemoSummary({value}:{value:Row}){const s=value.summary,p=value.protocol;return <>
 <Table headers={['训练区间','训练 / 观察行数','手动模拟日期','模拟现金（元）','证券']} rows={[[s.training_start+' — '+s.training_end,s.training_rows+' / '+s.observation_rows,s.daily_dates.join('、'),s.initial_cash,s.symbols.join('、')]]}/>
 <Info>模型：动量和成交量比，回看2日、标签1日，比较alpha 0.1与1；最多持有2只、单股上限60%、现金缓冲5%、全天成交参与率1%、滑点5bps。按次日收盘和全天成交量估算，不能证明开盘流动性或实际成交。</Info>
 <Info>合成费用假设：双边佣金0.03%、各最低5元；卖出印花税0.05%、过户费0；这不是官方或实际券商费率。最大持有{value.config.max_holding_sessions}个会话；成本后日/周/月报告，上海16:00截止，外部市场基准缺失。</Info>
 <JsonDetails title="预览完整合成材料（含日历及费用）" value={p}/></>;}
