// Requires preceding CONT35 synthetic worker flow in the same isolated runtime.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const seed=JSON.parse(fs.readFileSync(path.join(out,'cont35-failure-review-browser-summary.json')));
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));const headers={Authorization:'Bearer '+token};
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 async function post(p,data,expected=201){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(r.status()!==expected)throw Error(p+' '+r.status()+' '+await r.text());return r.json();}
 try{
  const control=await get('/runtime-controls'),old=await get('/research-batches/'+seed.old_batch),source=await get('/research-batches/'+seed.new_batch);
  const failure=seed.review.related_failures.find(f=>f.batch_id===seed.old_batch);expect(failure).toBeTruthy();
  const name='CONT36归因修订新批次';
  const next=await post('/research-batches',{name,experiment_id:source.experiment_id,holding_days:[3,5],stop_losses:['0.05'],max_candidates:2});
  const first=await post('/research-batches/'+next.id+'/failure-review/approve',{reason:'合成新增样本满足，测试修订前批准失效',confirmation:'APPROVE_ONE_NEW_EVALUATION_KEEP_HISTORY'});
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.goto(base+'/#research?id='+next.id);
  async function revise(disposition,reason){
   await page.getByLabel('人工归因',{exact:true}).fill('仅样本前提不足，不应泛化成该方法永久无效');
   await page.getByLabel('归因适用范围',{exact:true}).fill('只针对五日固定合成输入与本地退出网格');
   await page.getByLabel('归因修订理由',{exact:true}).fill(reason);
   await page.getByLabel('人工异议状态',{exact:true}).selectOption(disposition);
   await page.getByLabel('我确认只追加人工归因，保留原失败与未知计数，不批准或启动任务',{exact:true}).check();
   const response=page.waitForResponse(r=>r.url().endsWith('/'+failure.id+'/revisions')&&r.request().method()==='POST');
   await page.getByRole('button',{name:'追加归因修订',exact:true}).click();const r=await response;expect(r.status()).toBe(201);return r.json();
  }
  const disputed=await revise('DISPUTED','先记录人工异议，停止使用未经核对的归因');
  let view=await get('/research-batches/'+next.id+'/failure-review');expect(view.blocked_reason).toBe('RESEARCH_FAILURE_ATTRIBUTION_DISPUTED');expect(view.approval).toBe(null);
  await post('/research-batches/'+next.id+'/runs',{},409);expect((await get('/research-batches/'+next.id)).job_id).toBe(null);
  await page.reload();await expect(page.getByLabel('人工归因',{exact:true})).toBeVisible();
  const annotated=await revise('ANNOTATED','核对原批次后追加范围说明，结束人工异议但不批准');
  view=await get('/research-batches/'+next.id+'/failure-review');expect(view.eligible).toBe(true);expect(view.approval).toBe(null);
  await post('/research-batches/'+next.id+'/runs',{},409);expect((await get('/research-batches/'+next.id)).job_id).toBe(null);
  const history=await get('/research-failures/'+failure.id+'/revisions');expect(history.items.map(r=>r.disposition)).toEqual(['DISPUTED','ANNOTATED']);expect(history.items.every(r=>r.authority==='OPERATOR_DECLARATION')).toBe(true);
  await page.getByLabel('重新评价理由',{exact:true}).fill('重新检查原证据与全部修订后明确批准本次新评价');
  await page.getByLabel('我确认仅批准这个新版本的一次评价，保留旧失败与未知预算',{exact:true}).check();
  const ar=page.waitForResponse(r=>r.url().endsWith('/'+next.id+'/failure-review/approve')&&r.request().method()==='POST');await page.getByRole('button',{name:'批准一次新评价',exact:true}).click();const approved=await ar;expect(approved.status()).toBe(201);const fresh=await approved.json();expect(fresh.id).not.toBe(first.id);
  const rr=page.waitForResponse(r=>r.url().endsWith('/'+next.id+'/runs')&&r.request().method()==='POST');await page.getByRole('row').filter({hasText:name}).getByRole('button',{name:'启动批次',exact:true}).click();const r=await rr;expect(r.status()).toBe(202);const job=await r.json();
  await expect.poll(async()=>(await get('/jobs/'+job.job_id)).status,{timeout:60000}).toBe('SUCCEEDED');
  expect((await get('/research-batches/'+seed.old_batch)).budget).toEqual(old.budget);expect((await get('/research-batches/'+seed.old_batch)).job_error).toEqual(old.job_error);
  expect((await get('/research-batches/'+next.id+'/report')).research_conclusion).toBe('INCONCLUSIVE');
  await page.reload();await expect(page.getByText('仅样本前提不足，不应泛化成该方法永久无效',{exact:false}).first()).toBeVisible();
  const after=await get('/runtime-controls');expect(after.stopped).toBe(control.stopped);expect(after.live_enabled).toBe(false);expect(errors).toEqual([]);
  fs.writeFileSync(path.join(out,'cont36-failure-revisions-browser-summary.json'),JSON.stringify({status:'PASS',data_scope:'CONT35_SELF_AUTHORED_SYNTHETIC_FIXTURE',flows:['append-dispute-original-failure-preserved','dispute-stales-approval-and-blocks-runs','append-context-retains-dispute-history-no-automatic-approval','explicit-new-approval-and-worker-run','reload-revision-chain-and-old-unknown-preserved'],failure_id:failure.id,batch_id:next.id,old_approval:first.id,new_approval:fresh.id,disputed,annotated,history,old_budget:old.budget,job_id:job.job_id,page_errors:errors},null,2));
  await page.screenshot({path:path.join(out,'cont36-failure-revisions.png'),fullPage:true});console.log('PASS CONT36 append-only attribution and explicit dispute resolution actual UI/API/worker');
 }catch(e){await page.screenshot({path:path.join(out,'cont36-failure-revisions-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
