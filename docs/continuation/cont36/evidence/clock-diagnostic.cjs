// Actual browser/API, synthetic persisted anomaly; never alters the host clock.
const fs=require('fs'),path=require('path'),cp=require('child_process');
const {chromium,expect}=require('/workspace/Codex-AG/apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR,runtime=process.env.ASHARE_BROWSER_VAR;
 const tokens=JSON.parse(fs.readFileSync(path.join(runtime,'auth_tokens.json')));
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 const observations=[];page.on('response',async r=>{if(r.url().endsWith('/api/v1/queue-clock')){try{observations.push({at:Date.now(),status:r.status(),body:await r.json()});}catch(e){observations.push({error:String(e)});}}});
 const headers={Authorization:'Bearer '+tokens.owner};
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 try {
  const before=await get('/queue-clock'),stopBefore=await get('/runtime-controls');expect(before.status).toBe('HEALTHY');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.goto(base+'/#risk');await expect(page.getByText(/队列时间检查正常 · 时间代际/)).toBeVisible();
  const seed=cp.spawnSync('/workspace/Codex-AG/.venv/bin/python',['-c',"from pathlib import Path; import sys; from apps.api import queue_clock as q; q.record_fault(Path(sys.argv[1]),q.ClockFault('QUEUE_CLOCK_SYNTHETIC_BROWSER_FAULT',q.sample()))",runtime],{cwd:'/workspace/Codex-AG',encoding:'utf8'});
  if(seed.status!==0)throw Error(seed.stderr);
 observations.push({at:Date.now(),source:'direct-after-fault',body:await get('/queue-clock')});
  await expect(page.getByText(/队列已受限，等待核对恢复 · 时间代际/)).toBeVisible({timeout:12000});
  await page.getByText('本地维护步骤',{exact:true}).click();await expect(page.getByText(/批准必须绑定预览摘要/)).toBeVisible();
  await page.reload();await expect(page.getByText(/队列已受限，等待核对恢复 · 时间代际/)).toBeVisible();
  const after=await get('/queue-clock'),stopAfter=await get('/runtime-controls');expect(after.persisted_status).toBe('RECOVERY_REQUIRED');expect(after.clock_epoch).toBe(before.clock_epoch);expect(stopAfter.stopped).toBe(stopBefore.stopped);expect(stopAfter.live_enabled).toBe(false);expect(errors).toEqual([]);
  await page.screenshot({path:path.join(out,'cont33-queue-clock-browser.png'),fullPage:true});
  fs.writeFileSync(path.join(out,'cont33-queue-clock-browser-summary.json'),JSON.stringify({status:'PASS',fault_scope:'SYNTHETIC_PERSISTED_FAULT_REAL_BROWSER_API',flows:['healthy-clock-visible','durable-block-visible','offline-preview-instructions','refresh-retains-block','STOP-and-live-unchanged'],before,after,page_errors:errors},null,2));
  console.log('PASS CONT33 queue clock diagnostic UI; offline recovery separately verified');
 } catch(e){await page.screenshot({path:path.join(out,'clock-diagnostic-failure.png'),fullPage:true});fs.writeFileSync(path.join(out,'clock-diagnostic-body.txt'),await page.locator('body').innerText());throw e;} finally {fs.writeFileSync(path.join(out,'clock-diagnostic-observations.json'),JSON.stringify(observations,null,2));await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
