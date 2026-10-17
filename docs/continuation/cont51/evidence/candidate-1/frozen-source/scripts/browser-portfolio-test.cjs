// Explicit synthetic inputs -> fixed predictions -> real worker cost ledger.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {isDeepStrictEqual:equal}=require('util');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const headers={Authorization:'Bearer '+token};
 async function post(p,data){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(!r.ok())throw Error(await r.text());return r.json();}
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 async function click(scope,label,suffix){const w=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await scope.getByRole('button',{name:label,exact:true}).click();const r=await w;if(!r.ok())throw Error(await r.text());return r.json();}
 try{
  const demo=await post('/datasets/demo',{});
  if(!demo)throw Error('Missing explicitly synthetic demo fixture');
  const raw=await (await page.request.get(base+'/api/v1/datasets/'+demo.id+'/rows',{headers})).json();
  const allowed=['symbol','date','open','high','low','close','volume','available_at','event_time','revision','trade_status','limit_up_price','limit_down_price','price_type','currency','volume_unit','company_action'];
  const rows=raw.items.map(row=>Object.fromEntries(allowed.map(key=>[key,row[key]])));
  const dates=[...new Set(rows.map(r=>r.date))].sort();
  for(const row of rows){row.limit_up_price=Number((row.high*1.2).toFixed(2));row.limit_down_price=Number((row.low*0.8).toFixed(2));if(row.date>dates[68])row.volume=100000;if(row.date===dates[69]){row.trade_status='SUSPENDED';row.volume=0;}}
  const calendar=[];
  for(let d=new Date(demo.start_date+'T00:00:00Z');d<=new Date(demo.end_date+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1)){
   for(const exchange of ['SH','SZ'])calendar.push({exchange,date:d.toISOString().slice(0,10),is_open:d.getUTCDay()!==0&&d.getUTCDay()!==6,available_at:'2024-01-01T00:00:00Z',reason:'Synthetic weekday calendar; not exchange evidence'});
  }
  const reference={name:'浏览器合成主数据日历',source:'browser-owned-synthetic-fixture',source_version:'cont02-v1',source_document:'fixture://browser-reference',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:demo.start_date,coverage_end:demo.end_date,calendar,instruments:demo.symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',effective_to:dates[69],available_at:'2000-01-01T00:00:00Z'},{status:'SUSPENDED',effective_from:dates[69],effective_to:dates[70],available_at:'2000-01-01T00:00:00Z'},{status:'TRADING',effective_from:dates[70],available_at:'2000-01-01T00:00:00Z'}]}))};
  const refRequest=await page.request.post(base+'/api/v1/data/reference-versions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:reference});
  if(refRequest.status()!==201)throw Error(await refRequest.text());const ref=await refRequest.json();
  const dataset=await post('/datasets/import',{name:'组合研究合成容量与停牌',source:'browser-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  const model=await post('/model-experiments',{name:'组合真实worker训练',dataset_id:dataset.id});
  await post('/model-experiments/'+model.id+'/runs',{});
  await expect.poll(async()=> (await get('/model-experiments/'+model.id)).status,{timeout:40000}).toBe('COMPLETED');
  const batch=await post('/model-experiments/'+model.id+'/predict',{dataset_id:dataset.id,as_of:dates[68]+'T23:59:59+08:00'});
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'预测组合研究',exact:true}).click();
  await page.getByLabel(/^组合使用的固定预测批次/).selectOption(batch.batch_id);
  await page.getByRole('button',{name:'发布研究输入版本',exact:true}).click();
  await expect(page.getByRole('button',{name:'加载明确标记的合成示例',exact:true}).first()).toBeEnabled();
  const versions={};
  for(const [kind,title] of [['portfolio-policies','组合政策版本'],['portfolio-rules','撮合与费用规则版本'],['research-account-snapshots','研究账户快照']]){
   const panel=page.locator('section').filter({has:page.getByRole('heading',{name:title,exact:true})});
   await panel.getByRole('button',{name:'加载明确标记的合成示例',exact:true}).click();
   versions[kind]=await click(panel,'发布'+title,'/'+kind);
  }
  for(const [label,kind] of [['组合政策版本','portfolio-policies'],['撮合与费用规则版本','portfolio-rules'],['研究账户快照版本','research-account-snapshots']]){
   const select=page.getByLabel(new RegExp('^'+label)).filter({has:page.locator('option')});await expect(select.locator('option[value="'+versions[kind].id+'"]')).toBeAttached();await select.selectOption(versions[kind].id);
  }
  const unverified=await post('/portfolio-rules',{...versions['portfolio-rules'].content,id:'explicit-unverified',provenance:'USER_DECLARED_UNVERIFIED'});
  // Reload choices explicitly after independent publication; no target silently substitutes rules.
  await page.reload();await page.getByLabel(/^组合使用的固定预测批次/).selectOption(batch.batch_id);
  await page.getByLabel(/^组合政策版本/).selectOption(versions['portfolio-policies'].id);await page.getByLabel(/^研究账户快照版本/).selectOption(versions['research-account-snapshots'].id);await page.getByLabel(/^撮合与费用规则版本/).selectOption(unverified.id);
  const rejected=page.waitForResponse(r=>r.url().endsWith('/portfolios/targets')&&r.request().method()==='POST');await page.getByRole('button',{name:'计算并保存目标组合',exact:true}).click();if((await rejected).ok())throw Error('Unverified rules accepted');await expect(page.getByRole('alert').first()).toBeVisible();
  await page.getByLabel(/^撮合与费用规则版本/).selectOption(versions['portfolio-rules'].id);
  const target=await click(page,'计算并保存目标组合','/portfolios/targets');
  if(!target.content.target.orders.length)throw Error('Missing proposed orders');
  await page.getByLabel(/^组合研究结束日期/).fill(dates[73]);
  const job=await click(page,'启动成本后组合研究','/portfolios/targets/'+target.id+'/runs');
  await expect.poll(async()=> (await get('/jobs/'+(job.job_id||job.id))).status,{timeout:40000}).toBe('SUCCEEDED');
  const envelope=await get('/portfolios/targets/'+target.id+'/report'),report=envelope.content.report;
  fs.writeFileSync(path.join(out,'actual-worker-report.json'),JSON.stringify(report,null,2));
  if(!report.fills.length||!report.orders.some(o=>o.remaining_quantity>0)||!report.orders.some(o=>o.blocks.some(b=>b.reason_code==='SUSPENDED_OR_UNAVAILABLE')))throw Error('Missing actual partial fills/suspension evidence');
  const cents=report.ledger.reduce((n,e)=>n+e.cash_delta_cents,0),last=report.nav.at(-1);
  if(cents!==Math.round(Number(last.cash_cny)*100)||Number(last.cash_cny)<0)throw Error('Cash ledger mismatch');
  if(report.fills.some(f=>f.quantity%100!==0)||report.research_conclusion!=='INCONCLUSIVE')throw Error('Invalid lot/conclusion');
  await expect(page.getByText('停牌或证券不可用',{exact:false}).first()).toBeVisible({timeout:12000});
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'导出成本后组合报告',exact:true}).click();const exported=path.join(out,'portfolio-report-export.json');await (await download).saveAs(exported);if(!equal(JSON.parse(fs.readFileSync(exported)),report))throw Error('Export differs from actual report');
  if(report.transaction_metrics?.status!=='UNAVAILABLE'||Object.values(report.transaction_metrics.metrics).some(v=>v!==null))throw Error('Legacy coverage silently gained transaction metrics');
  await expect(page.getByRole('region',{name:'组合交易指标',exact:true})).toContainText('不可用');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(out,'portfolio-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['explicit-immutable-input-publication-ui','unverified-rule-block-ui','fixed-prediction-target-quantities-ui','actual-worker-suspension-partial-cost-ledger-ui','authenticated-report-export-ui','legacy-transaction-metrics-unavailable-ui'],model_id:model.id,batch_id:batch.batch_id,dataset_id:dataset.id,target,job,report,page_errors:errors},null,2));console.log('PASS portfolio: six real browser flows');
 }catch(e){await page.screenshot({path:path.join(out,'portfolio-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
