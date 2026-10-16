// Parent-managed actual browser/API/worker; owned synthetic scope, never FINAL.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url),{chromium,expect}=require('../apps/web/node_modules/@playwright/test');
const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR,varDir=process.env.ASHARE_BROWSER_VAR;
if(!base||!out||!varDir)throw Error('Parent-managed URL, VAR and EVIDENCE_DIR required');
const token=JSON.parse(fs.readFileSync(path.join(varDir,'auth_tokens.json'))).owner,headers={Authorization:'Bearer '+token};
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),errors=[],finalReads=[],evidence=[];
const cdp=await page.context().newCDPSession(page);await cdp.send('Network.enable',{maxTotalBufferSize:128*1024*1024,maxResourceBufferSize:32*1024*1024});
const save=(n,v)=>fs.writeFileSync(path.join(out,n),JSON.stringify(v,null,2),{flag:'wx'});
let releasePlanList=()=>{},domIdentity=null;
page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/final-report|scope=FULL|final-evaluations/.test(r.url()))finalReads.push(r.url());});
async function api(p,data){const r=data===undefined?await page.request.get(base+'/api/v1'+p,{headers}):await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});const v=await r.json();if(!r.ok())throw Error(p+' '+JSON.stringify(v));return v;}
async function click(label,suffix,status=null){const wait=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await page.getByRole('button',{name:label,exact:true}).click();const response=await wait,value=await response.json();evidence.push({label,path:suffix,status:response.status(),value});save('cont46-ui-response-'+evidence.length+'.json',evidence.at(-1));if(status===null?!response.ok():response.status()!==status)throw Error(suffix+' '+JSON.stringify(value));return value;}
async function fill(label,value){await page.getByLabel(label,{exact:true}).fill(String(value));}
async function readyPlan(id){const selected=page.getByTestId('walkforward-selected-plan');await expect(selected).toHaveText(id);await expect(selected).toHaveAttribute('data-detail-id',id);await expect(selected).toHaveAttribute('data-ready','true');await expect(page.getByRole('button',{name:'登记不可变滚动研究计划',exact:true})).toBeEnabled();await expect(page.getByRole('button',{name:'运行开发折叠',exact:true})).toBeEnabled();}
try{
 // Independently authored values/calendar; no read or mutation of previous suites' data.
 const dates=[],rows=[],symbols=['SH.600000','SH.600036','SZ.000001'];
 for(let d=new Date('2024-03-01T00:00:00Z');dates.length<80;d.setUTCDate(d.getUTCDate()+1))if(d.getUTCDay()!==0&&d.getUTCDay()!==6){const date=d.toISOString().slice(0,10),i=dates.length;dates.push(date);for(const [j,symbol]of symbols.entries()){const close=15+j*6+i*(.021+j*.003)+Math.sin(i/(4+j))*.4,open=close-Math.sin(i)*.04;rows.push({symbol,date,open:open.toFixed(2),high:(Math.max(open,close)+.12).toFixed(2),low:(Math.min(open,close)-.12).toFixed(2),close:close.toFixed(2),volume:1200000+i*1000+j*500,available_at:date+'T15:05:00+08:00',company_action:'NONE'});}}
 const calendar=[];for(let d=new Date(dates[0]+'T00:00:00Z');d<=new Date(dates.at(-1)+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1))for(const exchange of ['SH','SZ'])calendar.push({exchange,date:d.toISOString().slice(0,10),is_open:d.getUTCDay()!==0&&d.getUTCDay()!==6,available_at:'2024-01-01T00:00:00Z',reason:'Owned synthetic weekday calendar; not market evidence'});
 const reference=await api('/data/reference-versions',{name:'CONT46独立合成日历',source:'cont46-owned-synthetic-fixture',source_version:'v1',source_document:'fixture://cont46/owned',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:dates[0],coverage_end:dates.at(-1),calendar,instruments:symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))});
 const data=await api('/datasets/import',{name:'CONT46独立合成研究集合',source:'cont46-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:reference.id,rows});
 await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.goto(base+'/#research-campaigns');
 await fill('研究集合名称','CONT46普通用户固定集合');await fill('固定研究问题','共享预算是否保留未运行成员并阻止第二计划超额研究');await page.getByLabel('集合数据快照',{exact:true}).selectOption(data.id);await fill('集合标签期限（交易会话）',1);
 await fill('成员 1 身份','wf-a');await fill('成员 1 名称','开发成员A');await page.getByLabel('成员 1 家族',{exact:true}).selectOption('WALKFORWARD');await page.getByRole('button',{name:'添加草稿成员',exact:true}).click();await fill('成员 2 身份','wf-b');await fill('成员 2 名称','开发成员B');await page.getByLabel('成员 2 家族',{exact:true}).selectOption('WALKFORWARD');
 for(const [label,v]of Object.entries({'逻辑任务次数上限':1,'计划候选拟合次数上限':4,'比较臂次数上限':0,'复现任务次数上限':0}))await fill(label,v);
 const preview=await click('预览固定集合与历史占用','/research-campaigns/preview');if(preview.initial_usage.logical_runs!==0)throw Error('Owned fixture has unexpected prior search');await page.getByLabel('确认固定集合及历史预算',{exact:true}).check();const campaign=await click('登记固定研究集合','/research-campaigns');if(campaign.summary.hypothesis_count!==2)throw Error('Fixed denominator must be two');
 const end=d=>d+'T23:59:59.999999+08:00',span=(a,b)=>({start:dates[a],end:dates[b]});
 const body={name:'CONT46开发A',question:'固定两折开发和共享预算',hypothesis:'只有训练验证决定模型，未运行成员不从集合分母删除',model:{factors:['momentum','volume_ratio'],lookback:2,horizon:1,candidate_alphas:[.1,1]},plan:{id:'cont46-owned-folds',version:1,mode:'EXPANDING',refit_every_sessions:13,folds:[{fold_id:'F1',train:span(0,24),validation:span(27,34),test:span(37,45),refit_cutoff:end(dates[34])},{fold_id:'F2',train:span(0,37),validation:span(40,47),test:span(50,58),refit_cutoff:end(dates[47])}],final_holdout:span(62,79),evaluation_cutoff:end(dates[61]),final_evaluation_cutoff:end(dates[79]),embargo:{label_horizon_sessions:1,publish_delay_sessions:0}},uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:7,confidence:'0.95',minimum_sessions:20},method_known_at:'2024-01-01T00:00:00+08:00',historical_claim:'POST_HOC_TRANSFER',research_source:{kind:'USER_PROPOSAL',id:'cont46-owned-synthetic',version:'1',known_at:'2024-01-01T00:00:00+08:00'},max_seconds:30};
 await page.getByRole('link',{name:'AI 研究',exact:true}).click();await page.getByLabel('滚动研究原始快照',{exact:true}).selectOption(data.id);await page.getByRole('textbox',{name:/^滚动研究计划 JSON/}).fill(JSON.stringify(body));await page.getByLabel('WALKFORWARD研究集合',{exact:true}).selectOption(campaign.id);await page.getByLabel('WALKFORWARD固定成员',{exact:true}).selectOption('wf-a');const a=await click('登记不可变滚动研究计划','/walk-forward-plans');await readyPlan(a.id);
 const unbound=await click('运行开发折叠','/walk-forward-plans/'+a.id+'/development-runs',409);if(unbound.error?.code!=='CAMPAIGN_MEMBERS_UNBOUND')throw Error('Unbound family guard missing');
 // Hold only the authentic list response containing the new B, not its creation POST.
 // This deterministically exposes index-key DOM reuse when B is inserted before A.
 await expect(page.getByRole('button',{name:a.id,exact:true})).toBeVisible();
 let heldList=null;const listGate=new Promise(resolve=>{releasePlanList=resolve;});
 const listPattern='**/api/v1/walk-forward-plans';
 const holdNewList=async route=>{
  if(route.request().method()!=='GET'){await route.continue();return;}
  const response=await route.fetch(),value=await response.json(),items=value.items||[];
  const newB=items.find(v=>v.content?.config?.name==='CONT46开发B'&&v.content?.config?.campaign?.campaign_id===campaign.id);
  if(response.ok()&&newB&&items.some(v=>v.id===a.id)){
   if(!heldList)heldList={ids:items.map(v=>v.id),a_id:a.id,b_id:newB.id};
   await listGate;
  }
  await route.fulfill({response});
 };
 await page.route(listPattern,holdNewList);
 await page.getByRole('textbox',{name:/^滚动研究计划 JSON/}).fill(JSON.stringify({...body,name:'CONT46开发B'}));await page.getByLabel('WALKFORWARD固定成员',{exact:true}).selectOption('wf-b');const b=await click('登记不可变滚动研究计划','/walk-forward-plans');await readyPlan(b.id);
 await expect.poll(()=>Boolean(heldList),{timeout:15000}).toBe(true);
 if(heldList.b_id!==b.id||heldList.ids.indexOf(b.id)>=heldList.ids.indexOf(a.id))throw Error('Authentic list did not insert B before A; DOM regression precondition absent');
 const oldA=await page.getByRole('button',{name:a.id,exact:true}).elementHandle();
 if(!oldA)throw Error('Original A button must exist before list release');
 const beforeList=await oldA.evaluate(el=>({connected:el.isConnected,text:el.textContent.trim()}));
 if(!beforeList.connected||beforeList.text!==a.id)throw Error('Original A DOM identity missing before list release');
 releasePlanList();
 await expect(page.getByRole('button',{name:b.id,exact:true})).toBeVisible();
 const afterList=await oldA.evaluate(el=>({connected:el.isConnected,text:el.textContent.trim()}));
 domIdentity={authentic_list:heldList,before:beforeList,after:afterList,passed:!afterList.connected||afterList.text===a.id};
 save('cont46-list-dom-identity.json',domIdentity);
 await page.unroute(listPattern,holdNewList);await oldA.dispose();
 if(!domIdentity.passed)throw Error('Existing A button DOM was reused for B after authentic list insertion');

 await page.getByRole('button',{name:a.id,exact:true}).click();await readyPlan(a.id);const job=await click('运行开发折叠','/walk-forward-plans/'+a.id+'/development-runs');await expect.poll(async()=>(await api('/jobs/'+job.id)).status,{timeout:60000}).toBe('SUCCEEDED');
 await page.getByRole('button',{name:b.id,exact:true}).click();await readyPlan(b.id);const exhausted=await click('运行开发折叠','/walk-forward-plans/'+b.id+'/development-runs',409);if(exhausted.error?.code!=='CAMPAIGN_BUDGET_EXHAUSTED')throw Error('Cross-plan budget guard missing');
 await page.goto(base+'/#research-campaigns');await page.getByLabel('读取研究集合',{exact:true}).selectOption(campaign.id);const detail=await api('/research-campaigns/'+campaign.id);if(detail.summary.hypothesis_count!==2||detail.summary.used.logical_runs!==1||detail.summary.used.candidate_fits!==4||detail.summary.decision!=='INCONCLUSIVE'||detail.summary.members.find(m=>m.member_id==='wf-b').attempts.length!==0)throw Error('Shared usage / missing denominator changed');
 await expect(page.getByText('固定主要假设数 2',{exact:false})).toBeVisible();const downloaded=page.waitForEvent('download'),exportResponse=page.waitForResponse(r=>r.url().endsWith('/research-campaigns/'+campaign.id+'/bundle')&&r.request().method()==='GET');await page.getByRole('button',{name:'下载集合历史核查包',exact:true}).click();const response=await exportResponse;if(!response.ok())throw Error('Bundle export failed');const authenticated=await response.json(),anchor=authenticated.expected_sha256,file=path.join(out,'cont46-campaign-bundle.json');await(await downloaded).saveAs(file);const bytes=fs.readFileSync(file),envelope=JSON.parse(bytes);if(envelope.expected_sha256!==anchor||crypto.createHash('sha256').update(envelope.canonical_snapshot_json).digest('hex')!==anchor)throw Error('Actual download differs from authenticated export');save('cont46-external-anchor.json',{sha256:anchor,origin:'AUTHENTICATED_EXPORT_RESPONSE',file_sha256:crypto.createHash('sha256').update(bytes).digest('hex')});
 await page.getByLabel('集合历史包文件',{exact:true}).setInputFiles(file);await expect(page.getByLabel('独立保存的集合 SHA256',{exact:true})).toHaveValue('');await fill('独立保存的集合 SHA256',anchor);const verified=await click('明确核查集合历史包','/research-campaigns/verify');if(verified.status!=='VERIFIED_HISTORICAL_ACCOUNTING'||verified.live_authorized!==false)throw Error('Historical verify scope mismatch');
 await fill('独立保存的集合 SHA256','0'.repeat(64));const rejected=await click('明确核查集合历史包','/research-campaigns/verify',409);if(rejected.error?.code!=='CAMPAIGN_BUNDLE_IDENTITY')throw Error('Wrong external SHA accepted');
 const tampered=structuredClone(envelope);tampered.snapshot.summary.hypothesis_count=1;const tamperedFile=path.join(out,'cont46-tampered-campaign-bundle.json');save(path.basename(tamperedFile),tampered);await page.getByLabel('集合历史包文件',{exact:true}).setInputFiles(tamperedFile);await fill('独立保存的集合 SHA256',anchor);const tamperRejected=await click('明确核查集合历史包','/research-campaigns/verify',409);if(tamperRejected.error?.code!=='CAMPAIGN_CANONICAL_MISMATCH')throw Error('Tampered family denominator accepted');
 await page.screenshot({path:path.join(out,'cont46-campaign-history.png'),fullPage:true});if(errors.length||finalReads.length)throw Error(JSON.stringify({errors,finalReads}));
 save('cont46-browser-summary.json',{status:'PASS',actual_backend:true,synthetic:true,flows:['ordinary-preview-register-fixed-family','ordinary-WF-member-binding','unbound-family-run-blocked','authentic-list-insertion-preserves-plan-DOM-identity','real-DEVELOPMENT-worker','cross-plan-shared-budget-exhausted','missing-member-fixed-denominator','actual-download-external-anchor-upload-verify','wrong-anchor-rejected','tampered-denominator-rejected'],campaign_id:campaign.id,dataset_id:data.id,plans:[a.id,b.id],job_id:job.id,dom_identity:domIdentity,detail,verified,rejected,tamperRejected,page_errors:errors,final_reads:finalReads,limitations:['NO_REAL_MARKET_OR_LIVE_ACCEPTANCE','BUDGET_REJECTION_IS_NOT_A_CANCELLED_JOB','ONLY_WF_UI_FAMILY_IN_THIS_SCRIPT']});console.log('PASS CONT46: fixed family, two actual WF plans, shared budget, missing denominator, downloaded historical replay');
}catch(error){save('cont46-browser-failure-'+Date.now()+'.json',{message:String(error),evidence,dom_identity:domIdentity,page_errors:errors,final_reads:finalReads});await page.screenshot({path:path.join(out,'cont46-browser-failure-'+Date.now()+'.png'),fullPage:true}).catch(()=>{});throw error;}finally{releasePlanList();await browser.close();}
