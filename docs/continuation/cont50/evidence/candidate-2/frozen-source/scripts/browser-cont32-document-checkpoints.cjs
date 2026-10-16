// Actual browser/API/worker; self-authored synthetic text, no provider calls.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json')));
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 const headers={Authorization:'Bearer '+tokens.owner};
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 async function post(p,data){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(!r.ok())throw Error(await r.text());return r.json();}
 try{
  const before=await get('/runtime-controls');
  const item=await post('/research-items/imports',{title:'CONT32自编检查点验收文本',kind:'paper',source_url:'https://example.org/cont32-synthetic',external_id:'cont32-synthetic',license:'CC-BY-4.0'});
  const version=await post('/research-items/'+item.id+'/versions',{version:'synthetic-v1',content:'Self-authored engineering fixture.\n\nNot evidence of strategy returns.\n\nFormula $x=-2$ needs human review.',license:'CC-BY-4.0'});
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.goto(base+'/#library?id='+item.id);await page.locator('.version-block > summary').filter({hasText:version.version}).click();
  const waiting=page.waitForResponse(r=>r.url().endsWith('/document-jobs/parse')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'创建原文解析任务',exact:true}).click();const response=await waiting;expect(response.status()).toBe(202);const queued=await response.json(),id=queued.job_id||queued.id;
  await expect.poll(async()=>(await get('/jobs/'+id)).status,{timeout:60000}).toBe('SUCCEEDED');
  await expect(page.getByRole('region',{name:'文档检查点与恢复'})).toBeVisible();
  await expect(page.getByText('已保存 4 个单元（含任务清单或调用意图）。恢复会重新核对原文、版本和处理器。',{exact:true})).toBeVisible({timeout:15000});
  const checkpoint=await get('/jobs/'+id+'/document-checkpoints');expect(checkpoint.units).toEqual(['parse:manifest','segment:1','segment:2','segment:3']);expect(checkpoint.published).toBe(true);
  await page.reload();await page.locator('.version-block > summary').filter({hasText:version.version}).click();
  await expect(page.getByRole('region',{name:'文档检查点与恢复'})).toBeVisible();
  await expect(page.getByRole('button',{name:'核对后继续本任务',exact:true})).toHaveCount(0);
  const after=await get('/runtime-controls');expect(after.live_enabled).toBe(false);expect(after.stopped).toBe(before.stopped);expect(errors).toEqual([]);
  fs.writeFileSync(path.join(out,'cont32-checkpoints-browser-summary.json'),JSON.stringify({status:'PASS',data_scope:'SELF_AUTHORED_SYNTHETIC_TEXT',flows:['actual-worker-persisted-prefix-visible','refresh-retains-same-job','successful-job-no-resume','STOP-and-live-unchanged'],job_id:id,checkpoint,page_errors:errors},null,2));
  await page.screenshot({path:path.join(out,'cont32-checkpoints-browser.png'),fullPage:true});console.log('PASS CONT32 document checkpoints actual UI/API/worker');
 }catch(e){await page.screenshot({path:path.join(out,'cont32-checkpoints-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
