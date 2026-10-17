// Synthetic sample insufficiency through actual API/worker/UI; no external calls.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));const headers={Authorization:'Bearer '+token};
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 async function post(p,data,expected=201){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(r.status()!==expected)throw Error(p+' '+r.status()+' '+await r.text());return r.json();}
 try{
  const control=await get('/runtime-controls'),dates=['2025-03-03','2025-03-04','2025-03-05','2025-03-06','2025-03-07','2025-03-10','2025-03-11'];
  const calendar=[];for(let n=3;n<=11;n++){const date='2025-03-'+String(n).padStart(2,'0');for(const exchange of ['SH','SZ'])calendar.push({exchange,date,is_open:![8,9].includes(n),available_at:'2025-01-01T00:00:00Z',reason:'Synthetic calendar only'});}
  const reference=await post('/data/reference-versions',{name:'CONT35合成参考',source:'cont35-self-authored',source_version:'v1',source_document:'fixture://cont35',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:dates[0],coverage_end:dates[6],calendar,instruments:[{instrument_id:'ins_SH_600000',exchange:'SH',local_code:'600000',listed_at:'2000-01-01',name_history:[{name:'合成证券',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}]});
  async function make(count,name,source='cont35-self-authored'){
   const rows=dates.slice(0,count).map(date=>({symbol:'SH.600000',date,open:'10.00',high:'10.00',low:'10.00',close:'10.00',volume:1000000,available_at:date+'T16:00:00+08:00'}));
   const data=await post('/datasets/import',{name,source,license:'SELF-AUTHORED',synthetic:true,reference_version_id:reference.id,rows});
   const experiment=await post('/experiments',{name,dataset_id:data.id,strategy:'cash',lookback:2,holding_days:3,initial_cash:'10000.00',train_ratio:0.6});
   return post('/research-batches',{name,experiment_id:experiment.id,holding_days:[3,5],stop_losses:['0.05'],max_candidates:2});
  }
  const old=await make(5,'CONT35五日失败'),queued=await post('/research-batches/'+old.id+'/runs',{},202);
  await expect.poll(async()=>(await get('/jobs/'+queued.job_id)).status,{timeout:60000}).toBe('FAILED');
  const oldDetail=await get('/research-batches/'+old.id);expect(oldDetail.budget.actual_attempts).toBe(null);expect(oldDetail.budget.reserved_attempts).toBe(2);expect(oldDetail.job_error).toContain('RESEARCH_SAMPLE_INSUFFICIENT');
  const same=await make(5,'CONT35仅换来源','cont35-other-source-label');await post('/research-batches/'+same.id+'/runs',{},409);expect((await get('/research-batches/'+same.id)).job_id).toBe(null);
  const next=await make(7,'CONT35七日重新评价');const before=await get('/research-batches/'+next.id+'/failure-review');expect(before.eligible).toBe(true);expect(before.evidence_delta[0].added_dates).toEqual(dates.slice(5));
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.goto(base+'/#research?id='+old.id);
  const panel=page.locator('section.panel').filter({has:page.getByRole('heading',{name:'失败记录与条件化重新评价',exact:true})});
  await expect(panel).toBeVisible();await expect(panel.getByText('RESEARCH_SAMPLE_INSUFFICIENT',{exact:false}).first()).toBeVisible();
  await page.goto(base+'/#research?id='+next.id);await expect(panel).toBeVisible();
  await page.getByLabel('重新评价理由',{exact:true}).fill('合成数据新增两日，旧经济行与规则保持；仅重新评价，不代表策略有效。');
  await page.getByLabel('我确认仅批准这个新版本的一次评价，保留旧失败与未知预算',{exact:true}).check();
  const approvedResponse=page.waitForResponse(r=>r.url().endsWith('/'+next.id+'/failure-review/approve')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'批准一次新评价',exact:true}).click();const approved=await approvedResponse;expect(approved.status()).toBe(201);const approval=await approved.json();
  expect((await get('/research-batches/'+next.id)).job_id).toBe(null);
  const runResponse=page.waitForResponse(r=>r.url().endsWith('/'+next.id+'/runs')&&r.request().method()==='POST');
  await page.getByRole('row').filter({hasText:'CONT35七日重新评价'}).getByRole('button',{name:'启动批次',exact:true}).click();const run=await runResponse;expect(run.status()).toBe(202);const job=await run.json();
  await expect.poll(async()=>(await get('/jobs/'+job.job_id)).status,{timeout:60000}).toBe('SUCCEEDED');
  const report=await get('/research-batches/'+next.id+'/report');expect(report.research_conclusion).toBe('INCONCLUSIVE');expect(report.promotion_allowed).toBe(false);expect(report.budget.actual_attempts).toBe(2);expect(report.baseline.result.trades).toEqual([]);
  const finalReview=await get('/research-batches/'+next.id+'/failure-review');expect(finalReview.consumption.job_id).toBe(job.job_id);expect(finalReview.approval_history.some(a=>a.id===approval.id)).toBe(true);
  expect((await get('/research-batches/'+old.id)).budget).toEqual(oldDetail.budget);await page.reload();await expect(panel).toBeVisible();
  const after=await get('/runtime-controls');expect(after.stopped).toBe(control.stopped);expect(after.live_enabled).toBe(false);expect(errors).toEqual([]);
  fs.writeFileSync(path.join(out,'cont35-failure-review-browser-summary.json'),JSON.stringify({status:'PASS',data_scope:'SELF_AUTHORED_SYNTHETIC_5_TO_7_DATES',flows:['actual-worker-failed-precondition-visible','same-economic-data-new-label-blocked','changed-evidence-explicit-owner-approval-no-auto-run','explicit-run-new-result-old-unknown-retained','reload-history-and-consumption-retained'],old_batch:old.id,new_batch:next.id,old_job:queued.job_id,new_job:job.job_id,approval,review:finalReview,old_budget:oldDetail.budget,conclusion:report.research_conclusion,page_errors:errors},null,2));
  await page.screenshot({path:path.join(out,'cont35-failure-review.png'),fullPage:true});console.log('PASS CONT35 failure evidence and explicit bounded reevaluation actual UI/API/worker');
 }catch(e){await page.screenshot({path:path.join(out,'cont35-failure-review-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
