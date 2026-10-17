// Actual UI/API checks. Ordinary suite uses default-disabled network; never claims a remote download.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json')));
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const headers={Authorization:'Bearer '+tokens.owner};
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 async function post(p,data){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(!r.ok())throw Error(await r.text());return r.json();}
 async function click(label,suffix,status){const waiting=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await page.getByRole('button',{name:label,exact:true}).click();const r=await waiting;expect(r.status()).toBe(status);return r.json();}
 try{
  const before=await get('/runtime-controls');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  const preparedItem=process.env.ASHARE_ACQUISITION_ITEM,preparedVersion=process.env.ASHARE_ACQUISITION_VERSION;
  let item,version,blocked,denied,parsed;
  if(preparedItem&&preparedVersion){
   item=await get('/research-items/'+preparedItem);version=item.versions.find(v=>v.id===preparedVersion);if(!version)throw Error('Prepared version absent');
   await page.goto(base+'/#library?id='+item.id);await page.locator('.version-block > summary').filter({hasText:version.version}).click();
   const assets=await get('/research-versions/'+version.id+'/assets');if(!assets.items.length)throw Error('No published prepared asset');
   const asset=assets.items[0];await expect(page.getByText(asset.sha256,{exact:true}).first()).toBeVisible();
   const job=await click('解析此原件','/document-jobs/parse',202);
   await expect.poll(async()=>(await get('/jobs/'+(job.job_id||job.id))).status,{timeout:60000}).toBe('SUCCEEDED');
   const completed=await get('/jobs/'+(job.job_id||job.id));parsed=await get('/document-jobs/parses/'+completed.result.id);
   if(!parsed.segments.length)throw Error('No actual original segments parsed');
   await expect(page.locator('.parse-original').first()).toBeVisible({timeout:15000});
  }else{
   const cap=await get('/connectors/capabilities');expect(cap.remote_enabled).toBe(false);
   item=await post('/research-items/imports',{title:'CONT23明确合成远程关闭验收资料',kind:'paper',source_url:'https://arxiv.org/abs/1706.03762',external_id:'cont23-acquisition-disabled-synthetic',abstract:'仅合成元数据表单验证，不声称此论文下载或许可已核验。',license:'CC-BY-4.0'});
   await page.goto(base+'/#library?id='+item.id);await page.getByText('登记授权远程原件版本',{exact:true}).click();
   await page.getByLabel('远程版本标识',{exact:true}).fill('cont23-disabled-pdf-v1');await page.getByLabel('原件来源渠道',{exact:true}).selectOption('arxiv');await page.getByLabel('原件真实类型',{exact:true}).selectOption('PDF');
   await page.getByLabel('原件 HTTPS 地址',{exact:true}).fill('https://arxiv.org/pdf/1706.03762');await page.getByLabel('原件许可',{exact:true}).fill('unknown');await page.getByLabel('下载许可依据',{exact:true}).fill('合成验收声明，尚未核验真实授权；测试必须被未知许可阻止');
   denied=await click('登记远程版本','/research-items/'+item.id+'/acquisition-versions',409);
   await expect(page.getByRole('alert').last()).toBeVisible();
   await page.getByLabel('原件许可',{exact:true}).fill('CC-BY-4.0');await page.getByLabel('下载许可依据',{exact:true}).fill('仅合成表单许可声明，用于默认关闭路径；不是真实许可核验结论');
   version=await click('登记远程版本','/research-items/'+item.id+'/acquisition-versions',201);
   await page.reload();await page.locator('.version-block > summary').filter({hasText:version.version}).click();
   blocked=await click('提交本版本授权下载','/research-versions/'+version.id+'/downloads',409);
   expect(JSON.stringify(blocked)).toMatch(/REMOTE_DISABLED|BLOCKED_CONFIG|REMOTE_NOT_ENABLED/);
   const assets=await get('/research-versions/'+version.id+'/assets');expect(assets.items).toHaveLength(0);
   await expect(page.getByText('尚无通过发布与字节校验的原件',{exact:true})).toBeVisible();
   await expect(page.getByRole('button',{name:'解析此原件',exact:true})).toHaveCount(0);
   await page.reload();await page.locator('.version-block > summary').filter({hasText:version.version}).click();await expect(page.getByRole('button',{name:'提交本版本授权下载',exact:true})).toBeVisible();
  }
  const after=await get('/runtime-controls');expect(after.live_enabled).toBe(false);expect(after.stopped).toBe(before.stopped);expect(errors).toEqual([]);
  fs.writeFileSync(path.join(out,'library-acquisition-browser-summary.json'),JSON.stringify({status:'PASS',mode:preparedItem?'PREPARED_PUBLISHED_ASSET_PARSE_NOT_LIVE_DOWNLOAD':'DEFAULT_REMOTE_DISABLED_ACTUAL_API',item_id:item.id,version,denied,blocked,parsed,flows:preparedItem?['published-real-bytes-visible-and-explicit-parse']:['unknown-license-refused','version-registration-refresh','default-remote-disabled-no-asset-no-trading-change'],page_errors:errors},null,2));console.log('PASS library acquisition actual UI/API');
 }catch(e){await page.screenshot({path:path.join(out,'library-acquisition-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
