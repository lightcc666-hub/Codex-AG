// Actual browser/API; drop only the registered constraint in the isolated synthetic runtime.
const fs=require('fs'),path=require('path'),cp=require('child_process');
const {chromium,expect}=require('/workspace/Codex-AG/apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR,runtime=process.env.ASHARE_BROWSER_VAR;
 const tokens=JSON.parse(fs.readFileSync(path.join(runtime,'auth_tokens.json')));
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),errors=[];
 page.on('response',async r=>{if(r.url().endsWith('/library-index-health'))console.log('DIAGNOSTIC_RESPONSE',Date.now(),r.status(),await r.text());});
 page.on('pageerror',e=>errors.push(e.message));
 const headers={Authorization:'Bearer '+tokens.owner};
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 try {
  const before=await get('/library-index-health'),stopBefore=await get('/runtime-controls');expect(before.status).toBe('HEALTHY');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.goto(base+'/#risk');await expect(page.getByText(/资料裁决索引检查正常/)).toBeVisible();
  const seed=cp.spawnSync(path.join('/workspace/Codex-AG/scripts','../.venv/bin/python'),['-c',"from pathlib import Path; import sys; from apps.api import library_index_health as q; import sqlite3; c=sqlite3.connect(Path(sys.argv[1])/'research_catalog.sqlite'); c.execute('DROP INDEX library_import_decision_once'); c.commit(); c.close()",runtime],{cwd:path.join('/workspace/Codex-AG/scripts','..'),encoding:'utf8'});
  if(seed.status!==0)throw Error(seed.stderr);
  await expect(page.getByText(/资料裁决受限，等待核对恢复/)).toBeVisible({timeout:12000});
  await page.getByText('资料索引维护步骤',{exact:true}).click();await expect(page.getByText(/明确批准参数/)).toBeVisible();
  await page.reload();await expect(page.getByText(/资料裁决受限，等待核对恢复/)).toBeVisible();
  const after=await get('/library-index-health'),stopAfter=await get('/runtime-controls');expect(after.status).toBe('MISSING');expect(after.repair_allowed).toBe(true);expect(stopAfter.stopped).toBe(stopBefore.stopped);expect(stopAfter.live_enabled).toBe(false);expect(errors).toEqual([]);
  await page.screenshot({path:path.join(out,'cont34-library-index-health-browser.png'),fullPage:true});
  fs.writeFileSync(path.join(out,'cont34-library-index-health-browser-summary.json'),JSON.stringify({status:'PASS',fault_scope:'SYNTHETIC_MISSING_CONSTRAINT_REAL_BROWSER_API',flows:['healthy-index-visible','missing-index-visible','offline-preview-instructions','refresh-retains-block','STOP-and-live-unchanged'],before,after,page_errors:errors},null,2));
  console.log('PASS CONT34 business index diagnostic UI; offline recovery separately verified');
 } catch(e){console.log('POSTFAULT',JSON.stringify(await get('/library-index-health')));console.log('VISIBLE_STATE',(await page.locator('body').innerText()).slice(-12000));throw e;} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
