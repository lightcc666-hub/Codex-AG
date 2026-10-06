// Explicit synthetic inputs -> fixed predictions -> real worker cost ledger.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {isDeepStrictEqual:equal}=require('util');
const {chromium,expect}=require('/workspace/research-build/ashare-research-system/apps/web/node_modules/@playwright/test');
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
  const symbol=dataset.symbols[0],source=await post('/portfolio-actions',{id:'synthetic-view-form-fixture',version:1,synthetic:true,source_version:'synthetic-pit-form-v1',available_at:dates[0]+'T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:dataset.start_date,coverage_end:dataset.end_date,status:'COMPLETE'})),actions:[{action_id:'synthetic-historical-dividend',instrument_id:'ins_'+symbol.replace('.','_'),symbol,action_type:'CASH_DIVIDEND',announcement_time:dates[60]+'T09:00:00+08:00',available_at:dates[60]+'T09:00:00+08:00',record_date:dates[64],ex_date:dates[65],pay_date:dates[66],cash_per_share:'0.50',share_ratio:'0',currency:'CNY',source_version:'synthetic-pit-form-v1',withholding_rate:'0',rounding:'HALF_UP_CENTS'}]});
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'AI 研究',exact:true}).click();
  await page.getByLabel(/^研究视图原始数据快照/).selectOption(dataset.id);await page.getByLabel(/^研究视图公司行为来源参考/).selectOption(source.id);await page.getByRole('button',{name:'从所选合成来源加载首版因子示例',exact:true}).click();
  const view=await click(page,'发布研究视图版本','/research-adjustment-versions');
  if(view.content.spec.factors[0].cash_per_old_share!=='0.50'||view.content.spec.factors[0].revision!==1)throw Error('View form lost explicit factor');
  fs.writeFileSync(path.join(out,'view-form-summary.json'),JSON.stringify({status:'PASS',scope:'actual publication form only; training integration pending',source,view,errors},null,2));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
