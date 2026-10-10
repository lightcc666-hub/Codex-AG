// Real unified-error UI checks. No injected routes, synthetic failures or provider calls.
const fs=require('fs'),path=require('path');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,output=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json')));
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:1000},locale:'zh-CN'}),errors=[],records=[];
 page.on('pageerror',e=>errors.push(e.message));
 async function checkResponse(response,status){
  if(response.status()!==status)throw Error(`Expected ${status}, got ${response.status()}`);
  const body=await response.json(),e=body.error;
  if(!e||typeof e.request_id!=='string'||e.request_id!==body.request_id||typeof e.retryable!=='boolean'||typeof e.next_action!=='string'||typeof e.resource_scope!=='string')throw Error('Missing unified metadata');
  await expect(page.getByRole('alert').filter({hasText:'服务请求 ID：'+e.request_id}).first()).toBeVisible();
  await expect(page.getByRole('alert').filter({hasText:'受影响范围：'+e.resource_scope}).first()).toBeVisible();
  await expect(page.getByRole('alert').filter({hasText:'下一步：'+e.next_action}).first()).toBeVisible();
  records.push({http_status:status,code:e.code,request_id:e.request_id,retryable:e.retryable,resource_scope:e.resource_scope});return body;
 }
 try{
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  const missing=page.waitForResponse(r=>r.url().endsWith('/datasets/missing-e014'));
  await page.goto(base+'/#data?id=missing-e014');await checkResponse(await missing,404);
  await page.getByRole('link',{name:'数据中心',exact:true}).click();
  await page.getByRole('button',{name:'导入数据',exact:true}).click();
  const invalid=[{symbol:'SH.600000',date:'not-a-date',open:'10',high:'11',low:'9',close:'10',volume:100,available_at:'2025-01-02T15:01:00+08:00'}];
  await page.getByLabel(/^选择本地文件/).setInputFiles({name:'synthetic-invalid-validation.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(invalid))});
  await page.getByLabel(/^数据性质/).selectOption('true');
  const validation=page.waitForResponse(r=>r.url().endsWith('/datasets/import')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'校验并发布快照',exact:true}).click();const rejected=await checkResponse(await validation,422);
  if(!rejected.error.details?.length)throw Error('Validation response lacks safe field details');
  for(const detail of rejected.error.details)await expect(page.getByRole('alert').filter({hasText:detail.field+'：'+detail.message}).first()).toBeVisible();
  if(!tokens.viewer)throw Error('Missing actual viewer role fixture');
  await page.evaluate(value=>sessionStorage.setItem('ashare.session',value),tokens.viewer);await page.reload();
  const forbidden=page.waitForResponse(r=>r.url().endsWith('/datasets/demo')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'创建演示快照',exact:true}).click();await checkResponse(await forbidden,403);
  await page.evaluate(()=>sessionStorage.setItem('ashare.session','invalid-browser-e014-token'));
  const unauthorized=page.waitForResponse(r=>r.url().endsWith('/datasets')&&r.request().method()==='GET'&&r.request().headers().authorization==='Bearer invalid-browser-e014-token');await page.reload();await checkResponse(await unauthorized,401);
  await page.screenshot({path:path.join(output,'structured-error-ui.png'),fullPage:true});
  await page.evaluate(value=>sessionStorage.setItem('ashare.session',value),tokens.owner);await page.reload();await expect(page.getByRole('heading',{name:'数据中心',exact:true})).toBeVisible();
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(output,'errors-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,flows:['missing-resource-guidance-ui','safe-validation-details-ui','permission-guidance-ui','expired-auth-guidance-ui'],responses:records,page_errors:errors},null,2));
  console.log('PASS error UI chain: real 404/422/403/401 metadata and Chinese continuation guidance');
 }catch(error){await page.screenshot({path:path.join(output,'errors-browser-failure.png'),fullPage:true});throw error;}
 finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exit(1)});
