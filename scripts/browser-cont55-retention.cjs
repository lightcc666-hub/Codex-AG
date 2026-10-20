// Real registered versions/evidence; controlled transport delay, never fabricated API payloads.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json')));
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1450,height:1000},locale:'zh-CN'}),errors=[],requests=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(r.url().includes('/retention-preview'))requests.push({method:r.method(),url:r.url(),body:r.postData()});});
 const save=(name,value)=>fs.writeFileSync(path.join(out,name),JSON.stringify(value,null,2),{flag:'wx'});
 const auth=role=>({Authorization:'Bearer '+tokens[role]});
 const endpoint=(item,version)=>'/api/v1/research-items/'+item+'/versions/'+version+'/retention-preview';
 async function post(route,data){const r=await page.request.post(base+'/api/v1'+route,{headers:{...auth('owner'),'Idempotency-Key':crypto.randomUUID()},data});if(!r.ok())throw Error(route+' '+r.status()+' '+await r.text());return r.json();}
 function check(v){if(v.completeness!=='INCOMPLETE'||v.delete_authorized!==false||v.global_completeness!==false||!Array.isArray(v.adapter_unknowns))throw Error('Retention scope/authority was overstated');}
 const panel=()=>page.locator('section.panel').filter({has:page.getByRole('heading',{name:'资料版本保留预览',exact:true})});
 const result=()=>page.getByRole('region',{name:'版本保留预览结果',exact:true});
 async function refresh(route){const response=page.waitForResponse(r=>r.url()===base+route&&r.request().method()==='GET');await panel().getByRole('button',{name:'读取或刷新保留预览',exact:true}).click();const r=await response;if(!r.ok())throw Error(await r.text());const v=await r.json();check(v);await expect(result()).toBeVisible();return v;}
 let release=()=>{};
 try{
  const item=await post('/research-items/imports',{title:'CONT55保留预览自著资料',kind:'method',source_url:'https://example.com/cont55/retention',external_id:'cont55-retention-owned',abstract:'只读引用预览工程夹具，不是清理授权。',license:'SELF-AUTHORED'});
  const version=await post('/research-items/'+item.id+'/versions',{version:'retention-v1',content:'自著合成原文：已登记证据与资料版本保持引用关系，局部检查不授权删除。',license:'SELF-AUTHORED'});
  const other=await post('/research-items/'+item.id+'/versions',{version:'retention-v2',content:'自著合成第二原文版本：切换后必须显式重新读取，旧结果不得冒充当前结果。',license:'SELF-AUTHORED'});
  const evidence=await post('/research-items/'+item.id+'/evidence',{version_id:version.id,anchor:version.segments[0].anchor,quote:version.segments[0].original,claim:'局部引用检查不提供任何删除授权。',claim_type:'LIMITATION'});
  const otherItem=await post('/research-items/imports',{title:'CONT55独立切换资料',kind:'method',source_url:'https://example.com/cont55/retention-switch',external_id:'cont55-retention-switch',abstract:'对象切换检查',license:'SELF-AUTHORED'});
  const otherItemVersion=await post('/research-items/'+otherItem.id+'/versions',{version:'retention-switch-v1',content:'另一资料对象，不能显示前一对象保留结果。',license:'SELF-AUTHORED'});
  const route=endpoint(item.id,version.id),otherRoute=endpoint(item.id,other.id),roleChecks=[];
  for(const role of ['owner','researcher','viewer']){const r=await page.request.get(base+route,{headers:auth(role)});if(r.status()!==200)throw Error('Allowed role rejected: '+role);const report=await r.json();check(report);roleChecks.push({role,status:r.status(),report});}
  const denied=[];
  const unauth=await page.request.get(base+route);if(unauth.status()!==401)throw Error('Unauthenticated retention allowed');denied.push({role:'unauthenticated',status:unauth.status()});
  for(const role of ['library_worker','research_worker','evaluator']){if(!tokens[role])throw Error('Missing role fixture '+role);const r=await page.request.get(base+route,{headers:auth(role)});if(r.status()!==403)throw Error('Worker retention allowed '+role);denied.push({role,status:r.status()});}
  const query=await page.request.get(base+route+'?authorize_delete=true',{headers:auth('owner')});if(query.status()!==422)throw Error('Client query accepted');
  const body=await page.request.fetch(base+route,{method:'GET',headers:auth('owner'),data:{delete_authorized:true}});if(body.status()!==422)throw Error('GET body accepted');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.goto(base+'/#library?id='+item.id);
  await panel().getByLabel('保留预览资料版本',{exact:true}).selectOption(version.id);
  const selectedCount=requests.length;await page.waitForTimeout(4500);if(requests.length!==selectedCount)throw Error('Selection automatically fetched or polled retention');await expect(result()).toHaveCount(0);
  const first=await refresh(route);await expect(result()).toContainText('INCOMPLETE');await expect(result()).toContainText('删除授权：始终无');
  const idleCount=requests.length;await page.waitForTimeout(4500);if(requests.length!==idleCount)throw Error('Retention result polled automatically');
  // Hold the actual authenticated response; changing versions clears it immediately.
  let fetchedResolve;const fetched=new Promise(r=>{fetchedResolve=r;}),gate=new Promise(r=>{release=r;});
  await page.route(base+route,async r=>{const real=await r.fetch();fetchedResolve();await gate;await r.fulfill({response:real});},{times:1});
  await panel().getByRole('button',{name:'读取或刷新保留预览',exact:true}).click();await fetched;await expect(result()).toHaveCount(0);
  await panel().getByLabel('保留预览资料版本',{exact:true}).selectOption(other.id);await expect(result()).toHaveCount(0);
  const current=await refresh(otherRoute),currentJson=await result().locator('pre').textContent();
  const oldDelivered=page.waitForResponse(r=>r.url()===base+route);release();await oldDelivered;await page.waitForTimeout(100);await expect(result().locator('pre')).toHaveText(currentJson);
  // A real 401 response after a previous successful result must clear that result.
  await page.route(base+otherRoute,r=>r.continue({headers:{...r.request().headers(),authorization:'Bearer cont55-intentionally-invalid'}}),{times:1});
  const failureResponse=page.waitForResponse(r=>r.url()===base+otherRoute);await panel().getByRole('button',{name:'读取或刷新保留预览',exact:true}).click();if((await failureResponse).status()!==401)throw Error('Expected actual authorization failure');
  await expect(result()).toHaveCount(0);await expect(panel().getByRole('alert')).toContainText('旧结果已清空');
  const recovered=await refresh(otherRoute);
  await page.goto(base+'/#library?id='+otherItem.id);await expect(panel().getByLabel('保留预览资料版本',{exact:true})).toHaveValue('');await expect(result()).toHaveCount(0);
  await panel().getByLabel('保留预览资料版本',{exact:true}).selectOption(otherItemVersion.id);const switched=await refresh(endpoint(otherItem.id,otherItemVersion.id));
  for(const request of requests)if(request.method!=='GET'||request.body!==null)throw Error('Retention UI sent mutation or body');
  if(errors.length)throw Error(JSON.stringify(errors));
  await page.screenshot({path:path.join(out,'cont55-retention-preview.png'),fullPage:true});
  save('cont55-retention-browser-summary.json',{status:'PASS',actual_backend:true,fixture:{item_id:item.id,version_ids:[version.id,other.id],evidence_id:evidence.id,switch_item_id:otherItem.id},role_checks:roleChecks,denied,query_status:query.status(),body_status:body.status(),ui_reports:{first,current,recovered,switched},manual_get_only:true,no_poll:true,stale_results_cleared:true,out_of_order_rejected:true,delete_authorized:false,completeness:'INCOMPLETE',scope:'REGISTERED_RESEARCH_VERSION_AND_EVIDENCE_ONLY',page_errors:errors,retention_ui_request_count:requests.length,limits:['OTHER_FAMILIES_UNSCANNED','ACTIVE_WAL_MAY_FAIL_CLOSED','NO_DELETE_OR_BACKUP_OR_RESTORE']});
 }catch(e){save('cont55-retention-failure-'+Date.now()+'.json',{error:String(e),page_errors:errors});await page.screenshot({path:path.join(out,'cont55-retention-failure-'+Date.now()+'.png'),fullPage:true}).catch(()=>{});throw e;}finally{release();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
