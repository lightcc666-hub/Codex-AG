// Called only by the isolated CONT37 supervisor after a real SQLite FULL failure.
const fs=require('fs'),path=require('path');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const fixture=JSON.parse(fs.readFileSync(process.env.CONT37_BROWSER_INPUT));
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 async function get(p){const response=await page.request.get(base+'/api/v1'+p,{headers:{Authorization:'Bearer '+token}});expect(response.ok()).toBe(true);return response.json();}
 async function openVersion(){await page.goto(base+'/#library?id='+fixture.item_id);const summary=page.locator('.version-block > summary').filter({hasText:fixture.version_label});await expect(summary).toBeVisible();if((await summary.locator('..').getAttribute('open'))===null)await summary.click();}
 try{
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.evaluate(f=>sessionStorage.setItem('ashare.document-parse.'+f.version_id,f.job_id),fixture);
  await openVersion();
  const panel=page.getByRole('region',{name:'文档检查点与恢复',exact:true});
  const history=page.getByRole('region',{name:'存储故障历史',exact:true});
  await expect(panel).toBeVisible();await expect(panel.getByText('已保存 2 个单元',{exact:false})).toBeVisible();
  await expect(history).toContainText('写入检查点');await expect(history).toContainText('segment:2');
  await expect(history).toContainText('DOCUMENT_CHECKPOINT_STORAGE_FULL');await expect(history).toContainText('UNKNOWN（未知）');
  await expect(history).toContainText('WORKER_OBSERVATION');await expect(history).toContainText('能读取检查点前缀不证明容量可写');
  expect((await get('/jobs/'+fixture.job_id)).status).toBe('FAILED');
  await panel.screenshot({path:path.join(out,'cont37-storage-failed-history.png')});
  await panel.getByLabel('继续原因',{exact:true}).fill('已核对合成SQLite页数限制并解除测试上限，保留两项前缀、原失败与未知预算。');
  const resumedResponse=page.waitForResponse(r=>r.url().endsWith('/'+fixture.job_id+'/resume-document')&&r.request().method()==='POST');
  await panel.getByRole('button',{name:'核对后继续本任务',exact:true}).click();
  const resumed=await resumedResponse;expect(resumed.status()).toBe(200);
  await expect.poll(async()=>(await get('/jobs/'+fixture.job_id)).status,{timeout:45000}).toBe('SUCCEEDED');
  const job=await get('/jobs/'+fixture.job_id);expect(job.attempt).toBe(2);
  await expect(panel.getByText('已保存 3 个单元',{exact:false})).toBeVisible({timeout:15000});
  expect((await get('/jobs/'+fixture.job_id+'/document-diagnostics')).items).toEqual(fixture.history);
  await page.reload();await openVersion();await expect(history).toContainText('DOCUMENT_CHECKPOINT_STORAGE_FULL');await expect(history).toContainText('UNKNOWN（未知）');
  expect(await get('/budgets')).toEqual(fixture.budgets);expect(await get('/runtime-controls')).toEqual(fixture.controls);expect(fixture.controls.stopped).toBe(true);expect(fixture.controls.live_enabled).toBe(false);expect(errors).toEqual([]);
  await panel.screenshot({path:path.join(out,'cont37-storage-resumed-history.png')});
  fs.writeFileSync(path.join(out,'cont37-storage-browser-summary.json'),JSON.stringify({status:'PASS',scope:'SELF_AUTHORED_SYNTHETIC_REAL_SQLITE_CEILING',flows:['native-full-failed-worker-with-two-prefixes-visible','safe-write-stage-unit-full-and-unknown-visible','explicit-owner-reason-original-resume','actual-worker-success-second-attempt-three-prefixes','reload-retains-original-failure-diagnostic','stop-and-unresolved-budget-preserved'],job_id:fixture.job_id,final_attempt:job.attempt,history:fixture.history,page_errors:errors},null,2));
  console.log('PASS CONT37 storage diagnostic history and explicit original resume: 6 flows');
 }catch(error){await page.screenshot({path:path.join(out,'cont37-storage-browser-failure.png'),fullPage:true,mask:[page.locator('.version-block')]});throw error;}finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1)});
