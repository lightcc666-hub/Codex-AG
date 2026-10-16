// Two real browser tabs demonstrate stale-write rejection and explicit reapplication.
const fs=require('fs'),path=require('path');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,output=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1440,height:1000},locale:'zh-CN'});
 const first=await context.newPage(),second=await context.newPage(),errors=[],stamp=Date.now().toString();
 for(const page of [first,second])page.on('pageerror',e=>errors.push(e.message));
 async function login(page){await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'设置与审计',exact:true}).click();await expect(page.getByLabel('项目名称',{exact:true})).not.toHaveValue('');}
 try{
  await login(first);await login(second);
  const initial=await (await first.request.get(base+'/api/v1/settings',{headers:{Authorization:'Bearer '+token}})).json();
  const firstName='先提交标签页-'+stamp,secondName='旧版草稿-'+stamp;
  await first.getByLabel('项目名称',{exact:true}).fill(firstName);await second.getByLabel('项目名称',{exact:true}).fill(secondName);
  const saved=first.waitForResponse(r=>r.url().endsWith('/settings')&&r.request().method()==='PUT');await first.getByRole('button',{name:'保存配置草稿',exact:true}).click();const accepted=await saved;if(accepted.status()!==200)throw Error(await accepted.text());
  let attempts=0;second.on('request',r=>{if(r.url().endsWith('/settings')&&r.method()==='PUT')attempts++;});
  const stale=second.waitForResponse(r=>r.url().endsWith('/settings')&&r.request().method()==='PUT');await second.getByRole('button',{name:'保存配置草稿',exact:true}).click();const rejected=await stale;if(rejected.status()!==409)throw Error('Stale tab overwrote newer settings');const conflict=(await rejected.json()).error;
  if(conflict.code!=='VERSION_CONFLICT'||conflict.conflict.submitted_version!==initial.version)throw Error('Missing stale version evidence');
  await expect(second.getByRole('alert').filter({hasText:'最新 project_name：'+firstName})).toBeVisible();
  await expect(second.getByRole('alert').filter({hasText:'手动重新填写'})).toBeVisible();await expect(second.getByLabel('项目名称',{exact:true})).toHaveValue(secondName);
  const latest=await (await first.request.get(base+'/api/v1/settings',{headers:{Authorization:'Bearer '+token}})).json();if(latest.project_name!==firstName||attempts!==1)throw Error('Conflict caused blind resubmit');
  await second.getByRole('button',{name:'重新读取配置（替换本地草稿）',exact:true}).click();await expect(second.getByLabel('项目名称',{exact:true})).toHaveValue(firstName);
  const reapplied='人工核对后草稿-'+stamp;await second.getByLabel('项目名称',{exact:true}).fill(reapplied);
  const corrected=second.waitForResponse(r=>r.url().endsWith('/settings')&&r.request().method()==='PUT');await second.getByRole('button',{name:'保存配置草稿',exact:true}).click();if((await corrected).status()!==200)throw Error('Explicit reapplication failed');
  await second.getByRole('link',{name:'技术资料库',exact:true}).click();
  const item={title:'Eigenvalue spectrum '+stamp,kind:'paper',source_url:'https://example.org/cont06-'+stamp,license:'SELF-AUTHORED'};
  const batch=[item,item,{...item,title:'Changed identity title '+stamp},{title:'流动性记录 '+stamp,kind:'paper',source_url:'https://example.org/restricted-'+stamp,license:'unknown'},{title:'',kind:'paper',source_url:'https://example.org/invalid-'+stamp,license:'SELF-AUTHORED'}];
  await second.getByLabel(/^批量资料 JSON 文件/).setInputFiles({name:'authorized-metadata-batch.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(batch))});
  const processed=second.waitForResponse(r=>r.url().endsWith('/research-items/batch-imports')&&r.request().method()==='POST');await second.getByRole('button',{name:'提交元数据批次',exact:true}).click();const processedResponse=await processed;if(processedResponse.status()!==200)throw Error(await processedResponse.text());const result=await processedResponse.json();
  const expected=['SUCCESS','DUPLICATE','MANUAL_MERGE_REQUIRED','LICENSE_RESTRICTED','FAILED'];if(result.status!=='PARTIAL'||JSON.stringify(result.items.map(x=>x.status))!==JSON.stringify(expected))throw Error('Mixed batch disposition mismatch: '+JSON.stringify(result));
  for(const label of ['元数据已导入','重复身份 · 未新建','待人工核对','许可受限 · 仅元数据','失败'])await expect(second.getByText(label,{exact:true}).first()).toBeVisible();
  if(result.items[3].imported!==true||result.items[4].imported!==false)throw Error('Metadata-only and failed outcomes conflated');
  await expect(second.getByText('部分处理 · 请逐项核对',{exact:true})).toBeVisible();
  await second.screenshot({path:path.join(output,'mixed-batch-results.png'),fullPage:true});
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(output,'versions-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,flows:['concurrent-tabs-stale-settings-rejected','manual-reload-reapply-settings','mixed-metadata-batch-per-item-results'],conflict:conflict.conflict,initial_version:initial.version,partial_batch:result,page_errors:errors},null,2));
  console.log('PASS versions UI chain: stale tab conflict, explicit reapplication and five mixed metadata dispositions');
 }catch(error){await second.screenshot({path:path.join(output,'versions-browser-failure.png'),fullPage:true});throw error;}
 finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exit(1)});
