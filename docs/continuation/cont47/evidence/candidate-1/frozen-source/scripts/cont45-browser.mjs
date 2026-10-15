// Actual UI/backend acceptance. Parent owns API/worker lifecycle; this script starts neither.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url);
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR,varDir=process.env.ASHARE_BROWSER_VAR;
if(!base||!out||!varDir)throw Error('Parent-managed URL, VAR and EVIDENCE_DIR required');
fs.mkdirSync(out,{recursive:true});
const token=JSON.parse(fs.readFileSync(path.join(varDir,'auth_tokens.json'))).owner;
const headers={Authorization:'Bearer '+token};
const supplied=process.env.ASHARE_CONT45_SOURCES?JSON.parse(fs.readFileSync(process.env.ASHARE_CONT45_SOURCES)):{};
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'});
// Evidence collection must accommodate bounded 16MiB product envelopes.
const cdp=await page.context().newCDPSession(page);
await cdp.send('Network.enable',{maxTotalBufferSize:128*1024*1024,maxResourceBufferSize:32*1024*1024});
const errors=[],finalReads=[],apiEvidence=[],uiEvidence=[];let ordinal=0;
const save=(name,value)=>fs.writeFileSync(path.join(out,name),JSON.stringify(value,null,2),{flag:'wx'});
page.on('pageerror',e=>errors.push(e.message));
page.on('request',r=>{if(/final-report|scope=FULL|final-evaluations/.test(r.url()))finalReads.push(r.url());});
async function request(p,data){const r=data===undefined?await page.request.get(base+'/api/v1'+p,{headers}):await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});const text=await r.text();let value;try{value=JSON.parse(text);}catch{value={unparsed_response:text.slice(0,500)};}return {status:r.status(),value};}
async function ok(p,data){const r=await request(p,data);if(r.status>=300)throw Error(p+' '+JSON.stringify(r));return r.value;}
async function click(label,suffix,expectedStatus=200){const pending=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await page.getByRole('button',{name:label,exact:true}).click();const response=await pending;const value=await response.json();save('cont45-ui-response-'+(++ordinal)+'.json',{path:suffix,status:response.status(),value});if(expectedStatus===409?response.status()!==409:!response.ok())throw Error(suffix+' '+JSON.stringify(value));return value;}
const metrics={frequency:'DAILY_SESSION',periods_per_year:252,annualization_method:'GEOMETRIC_PERIOD_COUNT',volatility_scaling:'SQRT_PERIODS',minimum_observations:2};
const predictions={version:'prediction-diagnostics-v1',group_count:3,score_direction:'HIGHER_IS_BETTER',minimum_cross_section:3,minimum_group_size:1,windows:[]};
const cutoff=supplied.cutoff||'2026-01-01T16:00:00+08:00';
const proposal=(family,id,enabled=true)=>({family,source_id:id,scope:'DEVELOPMENT',evaluation_cutoff:cutoff,metrics_spec:enabled?metrics:null,prediction_spec:enabled?predictions:null,strategy_version_id:null});
async function choose(family,id){await page.getByLabel('评价实验家族',{exact:true}).selectOption(family);await expect(page.getByLabel('评价来源对象',{exact:true}).locator('option').filter({hasText:id})).toHaveCount(1);await page.getByLabel('评价来源对象',{exact:true}).selectOption(id);await page.getByLabel('评价截止时点（带时区）',{exact:true}).fill(cutoff);}
async function enabled(value){await page.getByLabel('启用事后收益统计诊断',{exact:true}).setChecked(value);await page.getByLabel('启用事后预测分组诊断',{exact:true}).setChecked(value);if(value){await page.getByLabel('评价每年会话数',{exact:true}).fill('252');await page.getByLabel('评价最少观测会话',{exact:true}).fill('2');await page.getByLabel('预测诊断分组数',{exact:true}).fill('3');}}
async function downloadAndVerify(tag){const download=page.waitForEvent('download'),responsePending=page.waitForResponse(r=>r.url().endsWith('/research-evaluations/bundle')&&r.request().method()==='POST');await page.getByRole('button',{name:'导出本次事后评价包',exact:true}).click();const response=await responsePending;if(!response.ok())throw Error('Evaluation bundle export HTTP '+response.status());const filename=path.join(out,'cont45-'+tag+'-evaluation.json');await(await download).saveAs(filename);const bytes=fs.readFileSync(filename);if(bytes.length>16*1024*1024)throw Error('Downloaded evaluation exceeds product bundle limit');const downloaded=JSON.parse(bytes.toString('utf8'));const anchor=(await page.getByTestId('evaluation-export-sha').innerText()).trim();if(downloaded.bundle_sha256!==anchor||typeof downloaded.canonical_bundle_json!=='string'||crypto.createHash('sha256').update(downloaded.canonical_bundle_json,'utf8').digest('hex')!==anchor)throw Error('Actual downloaded payload does not match authenticated export anchor');save('cont45-ui-response-'+(++ordinal)+'.json',{path:'/research-evaluations/bundle',status:response.status(),evidence_source:'ACTUAL_BROWSER_DOWNLOAD',filename:path.basename(filename),file_sha256:crypto.createHash('sha256').update(bytes).digest('hex'),bundle_sha256:anchor});save('cont45-'+tag+'-external-anchor.json',{sha256:anchor,origin:'AUTHENTICATED_EXPORT_UI_SEPARATELY_RETAINED'});await page.getByLabel('待核查评价包文件',{exact:true}).setInputFiles(filename);await page.getByLabel('独立保存的评价 SHA256',{exact:true}).fill(anchor);const checked=await click('明确核查评价包','/research-evaluations/verify');if(checked.status!=='EXACT'||checked.live_authorized!==false||checked.whole_experiment_reconstructed!==false)throw Error('Unexpected derived replay '+JSON.stringify(checked));return {filename,anchor,checked};}
async function event(action,reason,id){await page.getByLabel('研究治理动作',{exact:true}).selectOption(action);await page.getByLabel('研究治理理由',{exact:true}).fill(reason);await page.getByRole('button',{name:'核对最新研究治理基线',exact:true}).click();await expect(page.getByRole('button',{name:'追加研究治理事件',exact:true})).toBeEnabled();return click('追加研究治理事件','/research-strategy-versions/'+id+'/events');}
try{
 // Optional setup: reuse published sources. No family is silently substituted.
 const selected={};
 for(const family of ['RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT']){
  const candidates=supplied[family]?[{id:supplied[family]}]:(await ok('/research-evaluations/sources?family='+family)).items.slice(0,12);
  const attempts=[];
  for(const candidate of candidates){const response=await request('/research-evaluations/preview',proposal(family,candidate.id));attempts.push({source_id:candidate.id,...response});if(response.status<300){selected[family]=candidate.id;break;}}
  apiEvidence.push({family,status:selected[family]?'ACTUAL_API_PREVIEW_PASSED':'BLOCKED_OR_NO_PUBLISHED_SOURCE',attempts});
 }
 // A fresh RULE fixture uses only a permitted early prefix, never sealed final rows.
 if(!selected.RULE_BASELINE){
  const demo=await ok('/datasets/demo',{});const early=new Date(demo.start_date+'T00:00:00Z');early.setUTCDate(early.getUTCDate()+35);const asof=early.toISOString();
  const raw=await request('/datasets/'+demo.id+'/rows?limit=5000&as_of='+encodeURIComponent(asof));
  save('cont45-rule-fixture-prefix-access.json',{status:raw.status,code:raw.value.detail?.code,as_of:asof});
  if(raw.status>=300)throw Error('Early fixture source is blocked; preserve guard: '+JSON.stringify(raw.value));
  const keys=['symbol','date','open','high','low','close','volume','available_at','event_time','revision','trade_status','limit_up_price','limit_down_price','price_type','currency','volume_unit','company_action'];
  const rows=raw.value.items.map(row=>Object.fromEntries(keys.filter(k=>row[k]!==undefined).map(k=>[k,row[k]])));
  const data=await ok('/datasets/import',{name:'CONT45 explicit early synthetic rule fixture',source:'cont45-browser-owned-prefix',license:'SELF-AUTHORED',synthetic:true,rows});
  const experiment=await ok('/experiments',{name:'CONT45 finite governance browser fixture',dataset_id:data.id});
  const job=await ok('/experiments/'+experiment.id+'/runs',{});
  await expect.poll(async()=>(await ok('/jobs/'+job.id)).status,{timeout:60000}).toBe('SUCCEEDED');
  const actual=await ok('/research-evaluations/preview',proposal('RULE_BASELINE',experiment.id));selected.RULE_BASELINE=experiment.id;
  apiEvidence.push({family:'RULE_BASELINE',status:'ACTUAL_API_PREVIEW_PASSED',fixture:'UNSEALED_EARLY_PREFIX',source_id:experiment.id,result:actual});
 }
 save('cont45-six-family-api-scope.json',apiEvidence);
 if(!selected.WALKFORWARD||!selected.PERIOD_REPORT)throw Error('Requires already published DEVELOPMENT and period report (run cont44 first-trial fixture beforehand)');
 await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'统一研究评价',exact:true}).click();
 for(const family of ['WALKFORWARD','PERIOD_REPORT']){
  await choose(family,selected[family]);await enabled(false);const unregistered=await click('预览统一事后评价','/research-evaluations/preview');
  if(unregistered.prediction_diagnostics.reason!=='NOT_REGISTERED')throw Error('Missing protocol must remain NOT_REGISTERED');
  await enabled(true);const preview=await click('预览统一事后评价','/research-evaluations/preview');
  if(preview.protocol_semantics!=='POST_HOC_DIAGNOSTIC')throw Error('Post-hoc must not claim preregistration');
  const checked=await downloadAndVerify(family.toLowerCase());uiEvidence.push({family,source_id:selected[family],unregistered,preview,verification:checked.checked});
  await page.screenshot({path:path.join(out,'cont45-'+family.toLowerCase()+'.png'),fullPage:true});
 }
 // A lost response exercises actual accepted request, retained body/key and explicit retry UI.
 const requests=[];const observe=r=>{if(r.url().endsWith('/research-evaluations/preview')&&r.method()==='POST')requests.push({body:r.postData(),key:r.headers()['idempotency-key']});};page.on('request',observe);
 await page.route('**/api/v1/research-evaluations/preview',async route=>{await route.fetch();await route.abort('failed');},{times:1});
 await page.getByRole('button',{name:'预览统一事后评价',exact:true}).click();await expect(page.getByRole('button',{name:'以原请求核对评价',exact:true})).toBeVisible();
 await expect(page.getByLabel('评价实验家族',{exact:true})).toBeDisabled();await click('以原请求核对评价','/research-evaluations/preview');page.off('request',observe);
 if(requests.length!==2||requests[0].body!==requests[1].body||requests[0].key!==requests[1].key)throw Error('Unknown response retry changed original body or key');
 save('cont45-unknown-response.json',{status:'PASS',same_body:true,same_key:true,explicit_retry:true});
 await choose('RULE_BASELINE',selected.RULE_BASELINE);await enabled(true);
 await click('预览研究版本固定组件','/research-strategy-versions/preview');await page.getByLabel('确认有限研究版本组件',{exact:true}).check();const version=await click('登记固定研究版本','/research-strategy-versions');
 await event('REQUESTED','CONT45 explicitly request finite historical research',version.id);
 await event('RESEARCH_USE_APPROVED','CONT45 owner review; no live or market qualification',version.id);
 const historyDownload=page.waitForEvent('download'),historyResponse=page.waitForResponse(r=>r.url().endsWith('/research-strategy-versions/'+version.id+'/history/export')&&r.request().method()==='GET');
 await page.getByRole('button',{name:'导出研究治理历史',exact:true}).click();const exportedHistory=await(await historyResponse).json();const historyFile=path.join(out,'cont45-approved-strategy-history.json');await(await historyDownload).saveAs(historyFile);save('cont45-approved-strategy-external-anchor.json',{sha256:exportedHistory.sha256,origin:'AUTHENTICATED_HISTORY_EXPORT_RESPONSE'});

 await page.getByRole('button',{name:'刷新已登记研究版本',exact:true}).click();await expect(page.getByLabel('以已登记研究版本使用',{exact:true}).locator('option').filter({hasText:version.id})).toHaveCount(1);await page.getByLabel('以已登记研究版本使用',{exact:true}).selectOption(version.id);
 const used=await click('预览统一事后评价','/research-evaluations/preview');const historical=await downloadAndVerify('approved-rule');
 await event('SUSPENDED','CONT45 pause future finite research use, retain immutable history',version.id);
 const blocked=await click('预览统一事后评价','/research-evaluations/preview',409);
 await page.getByLabel('待核查评价包文件',{exact:true}).setInputFiles(historical.filename);await page.getByLabel('独立保存的评价 SHA256',{exact:true}).fill(historical.anchor);
 const oldVerified=await click('明确核查评价包','/research-evaluations/verify');if(oldVerified.status!=='EXACT'||oldVerified.live_authorized!==false)throw Error('Historical replay improperly depends on current approval');

 await page.getByText('核对离线治理历史',{exact:true}).click();await page.getByLabel('研究治理快照文件',{exact:true}).setInputFiles(historyFile);await page.getByLabel('独立保存的治理 SHA256',{exact:true}).fill(exportedHistory.sha256);const historicalGovernance=await click('核对固定治理快照','/research-strategy-versions/verify');if(historicalGovernance.status!=='VERIFIED'||historicalGovernance.live_authorized!==false)throw Error('Historical governance verification mismatch');
 await page.screenshot({path:path.join(out,'cont45-suspended-history.png'),fullPage:true});
 if(errors.length||finalReads.length)throw Error(JSON.stringify({errors,finalReads}));
 save('cont45-browser-summary.json',{status:'PASS',actual_backend:true,synthetic:true,ui_families:['WALKFORWARD','PERIOD_REPORT','RULE_BASELINE'],six_family_api_scope:apiEvidence.map(({family,status})=>({family,status})),uiEvidence,governance:{version_id:version.id,used,blocked,historical_verification:oldVerified,historical_governance:historicalGovernance},unknown_response_retry:'PASS',final_reads:finalReads,page_errors:errors,limitations:['NOT_SIX_FAMILY_UI_COVERAGE','SOURCE_GUARDS_RETAINED','NO_REAL_MARKET_OR_LIVE_ACCEPTANCE']});
 console.log('PASS CONT45: WF/PERIOD UI, finite RULE governance, immutable historical replay; see explicit six-family API scope');
}catch(error){save('cont45-browser-failure-'+Date.now()+'.json',{message:String(error),apiEvidence,uiEvidence,page_errors:errors,final_reads:finalReads});await page.screenshot({path:path.join(out,'cont45-browser-failure-'+Date.now()+'.png'),fullPage:true}).catch(()=>{});throw error;}
finally{await browser.close();}
