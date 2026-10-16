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
  for(const [kind,title] of [['portfolio-policies','组合政策版本'],['portfolio-rules','撮合与费用规则版本'],['research-account-snapshots','研究账户快照'],['portfolio-actions','公司行为覆盖版本'],['portfolio-flows','模拟资金流评价版本']]){
   const panel=page.locator('section').filter({has:page.getByRole('heading',{name:title,exact:true})});
   await panel.getByRole('button',{name:'加载明确标记的合成示例',exact:true}).click();
   const input=panel.locator('textarea');const content=JSON.parse(await input.inputValue());
   if(kind==='portfolio-actions'){
    const symbol=dataset.symbols[0],common={instrument_id:'ins_'+symbol.replace('.','_'),symbol,announcement_time:dates[60]+'T09:00:00+08:00',available_at:dates[60]+'T09:00:00+08:00',record_date:dates[70],ex_date:dates[71],currency:'CNY',source_version:content.source_version,rounding:'HALF_UP_CENTS'};
    content.actions=[{...common,action_id:'synthetic-dividend',action_type:'CASH_DIVIDEND',pay_date:dates[73],cash_per_share:'0.50',share_ratio:'0',withholding_rate:'0'},{...common,action_id:'synthetic-bonus',action_type:'BONUS',share_credit_date:dates[72],tradable_date:dates[73],cash_per_share:'0',share_ratio:'0.10',withholding_rate:'0'}];
   }
   if(kind==='research-account-snapshots'){content.lots=[{lot_id:'synthetic-opening-lot',symbol:dataset.symbols[0],quantity:1000,sellable_quantity:0,frozen_quantity:1000,acquired_date:dates[60],reference_cost_cny:'10.00'}];}
   if(kind==='portfolio-flows')content.flows=[{flow_id:'synthetic-in',business_time:dates[71]+'T23:59:00+08:00',available_at:dates[60]+'T09:00:00+08:00',amount_cny:'1000.00',source:'SELF-AUTHORED SIMULATION ONLY'},{flow_id:'synthetic-out',business_time:dates[72]+'T23:59:00+08:00',available_at:dates[60]+'T09:00:00+08:00',amount_cny:'-500.00',source:'SELF-AUTHORED SIMULATION ONLY'}];
   await input.fill(JSON.stringify(content));
   versions[kind]=await click(panel,'发布'+title,'/'+kind);
  }
  for(const [label,kind] of [['组合政策版本','portfolio-policies'],['撮合与费用规则版本','portfolio-rules'],['研究账户快照版本','research-account-snapshots']]){
   const select=page.getByLabel(new RegExp('^'+label)).filter({has:page.locator('option')});await expect(select.locator('option[value="'+versions[kind].id+'"]')).toBeAttached();await select.selectOption(versions[kind].id);
  }
  await page.getByLabel(/^公司行为覆盖版本选择/).selectOption(versions['portfolio-actions'].id);await page.getByLabel(/^模拟资金流评价版本选择/).selectOption(versions['portfolio-flows'].id);
  for(const mode of ['UNKNOWN','RIGHTS']){
   const body=structuredClone(versions['portfolio-actions'].content);body.id='synthetic-block-'+mode;
   if(mode==='UNKNOWN')body.coverage.forEach(c=>c.status='UNKNOWN');else body.actions[0].action_type='RIGHTS';
   const blockedVersion=await post('/portfolio-actions',body);
   const rejected=await page.request.post(base+'/api/v1/portfolios/targets',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:{prediction_batch_id:batch.batch_id,policy_id:versions['portfolio-policies'].id,account_snapshot_id:versions['research-account-snapshots'].id,rules_id:versions['portfolio-rules'].id,action_version_id:blockedVersion.id,flow_version_id:versions['portfolio-flows'].id}});
   const error=await rejected.json();if(rejected.ok()||error.error?.code!==(mode==='UNKNOWN'?'ACTION_COVERAGE_UNKNOWN':'ACTION_UNSUPPORTED'))throw Error('Unknown/unsupported action did not fail closed: '+JSON.stringify(error));
  }
  const target=await click(page,'计算并保存目标组合','/portfolios/targets');
  if(!target.content.target.orders.length)throw Error('Missing proposed orders');
  await page.getByLabel(/^组合研究结束日期/).fill(dates[73]);
  const job=await click(page,'启动成本后组合研究','/portfolios/targets/'+target.id+'/runs');
  await expect.poll(async()=> (await get('/jobs/'+(job.job_id||job.id))).status,{timeout:40000}).toBe('SUCCEEDED');
  const envelope=await get('/portfolios/targets/'+target.id+'/report'),report=envelope.content.report;
  fs.writeFileSync(path.join(out,'actual-worker-report.json'),JSON.stringify(report,null,2));
  if(!report.ledger.some(e=>e.action_id==='synthetic-dividend')||!report.ledger.some(e=>e.action_id==='synthetic-bonus')||!report.ledger.some(e=>e.flow_id==='synthetic-in'))throw Error('Missing actual corporate actions and flow ledger');
  const evaluation=envelope.content.evaluation||report.evaluation;
  if(!evaluation||evaluation.status!=='EXACT'||evaluation.net_external_flow_cny!=='500.00'||evaluation.baselines.market_total_return.status!=='MISSING')throw Error('Missing exact flow evaluation/unknown benchmark');
  const near=(a,b)=>{if(Math.abs(Number(a)-Number(b))>1e-10)throw Error('Independent numeric mismatch '+a+' / '+b);};
  let unit=1;const checkpoints=report.valuation_checkpoints;
  checkpoints.forEach((p,i)=>{if(i&&p.checkpoint_type!=='FLOW_POST')unit*=p.nav_cents/checkpoints[i-1].nav_cents;if(p.checkpoint_type==='FLOW_POST'&&p.nav_cents!==checkpoints[i-1].nav_cents+p.external_flow_cents)throw Error('Cashflow fabricated profit');});
  near(evaluation.total_return,unit-1);near(evaluation.baselines.cash.total_return,0);let peak=1,mdd=0;for(const p of evaluation.unit_nav_points){peak=Math.max(peak,Number(p.unit_nav));mdd=Math.max(mdd,1-Number(p.unit_nav)/peak);}near(evaluation.max_drawdown,mdd);
  for(const frequency of ['weekly','monthly'])for(const period of evaluation.periods[frequency]){const factor=evaluation.unit_nav_points.filter(p=>p.date>=period.start_date&&p.date<=period.end_date).reduce((x,p)=>x*(1+Number(p.daily_return)),1);near(period.return,factor-1);}
  const ex=report.ledger.find(e=>e.event_type==='ACTION_EX_CASH'),pay=report.ledger.find(e=>e.event_type==='ACTION_PAY'),credit=report.ledger.find(e=>e.event_type==='ACTION_SHARE_CREDIT');
  if(ex.receivable_cash_delta_cents!==50000||pay.cash_delta_cents!==50000||pay.receivable_cash_delta_cents!==-50000||credit.quantity_delta!==100)throw Error('Entitlement/settlement double count or quantity mismatch');
  const position=d=>report.nav.find(p=>p.date===d).positions.find(p=>p.symbol===dataset.symbols[0]);if(position(dates[72]).sellable_qty!==0||position(dates[73]).sellable_qty!==100)throw Error('Bonus tradability timing mismatch');
  await expect(page.getByText('资金流中性评价',{exact:true})).toBeVisible({timeout:12000});
  const tm=report.transaction_metrics;
  if(!tm||tm.status!=='AVAILABLE'||tm.metrics.order_count!==report.orders.length||tm.metrics.fill_count!==report.fills.length||tm.metrics.executed_order_count!==new Set(report.fills.map(f=>f.order_id)).size)throw Error('Missing ledger-backed distinct transaction counts');
  if(tm.metrics.round_trip_count!==null||tm.metrics.win_rate!==null)throw Error('Unclosed positions fabricated round trips or wins');
  const toCents=v=>Math.round(Number(v)*100),notional=report.fills.reduce((v,f)=>v+toCents(f.notional_cny),0),fees=report.fills.reduce((v,f)=>v+toCents(f.fee_cny),0);
  near(tm.metrics.cost_to_initial_nav,fees/toCents(evaluation.initial_nav_cny));near(tm.metrics.cost_to_traded_notional,fees/notional);
  near(tm.metrics.fill_ratio,report.fills.reduce((v,f)=>v+f.quantity,0)/report.orders.reduce((v,o)=>v+o.quantity,0));
  let prior=toCents(evaluation.initial_nav_cny),turnover=0;
  const ends=report.valuation_checkpoints.filter(p=>p.checkpoint_type==='SESSION_END');
  for(const point of ends){const daily=tm.daily.find(d=>d.date===point.date),traded=report.fills.filter(f=>f.date===point.date).reduce((v,f)=>v+toCents(f.notional_cny),0);if(!daily)throw Error('Missing daily transaction source');near(daily.denominator_prior_session_nav_cny,prior/100);near(daily.gross_one_way_turnover,traded/prior);near(daily.cash_share,point.cash_cents/point.nav_cents);turnover+=traded/prior;prior=point.nav_cents;}
  near(tm.metrics.turnover,turnover);
  const transactions=page.getByRole('region',{name:'组合交易指标',exact:true});
  await expect(transactions).toBeVisible();
  for(const [suffix,value] of [['order-count',tm.metrics.order_count],['executed-order-count',tm.metrics.executed_order_count],['fill-count',tm.metrics.fill_count]])await expect(page.getByTestId('transaction-'+suffix)).toHaveText(String(value));
  await expect(page.getByTestId('transaction-round-trip-count')).toContainText('未知');await expect(page.getByTestId('transaction-win-rate')).toContainText('未知');
  await page.reload();await expect(transactions).toBeVisible();
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'导出成本后组合报告',exact:true}).click();const exported=path.join(out,'actions-report-export.json');await (await download).saveAs(exported);const saved=JSON.parse(fs.readFileSync(exported));if(!equal(saved,report)||!equal(saved.evaluation,evaluation))throw Error('Export differs from actual report/evaluation');
  const viewer=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).viewer;
  const viewerReport=await page.request.get(base+'/api/v1/portfolios/targets/'+target.id+'/report',{headers:{Authorization:'Bearer '+viewer}});
  if(!viewerReport.ok()||!equal((await viewerReport.json()).content.report.transaction_metrics,tm))throw Error('Viewer cannot read same fixed metrics');
  const forbidden=await page.request.post(base+'/api/v1/portfolios/targets/'+target.id+'/runs',{headers:{Authorization:'Bearer '+viewer,'Idempotency-Key':crypto.randomUUID()},data:{end_date:dates[73]}});if(forbidden.status()!==403)throw Error('Viewer gained write permission');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(out,'actions-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['explicit-action-flow-version-publication-ui','actual-worker-dividend-bonus-flow-ui','unknown-unsupported-actions-fail-closed-api','independent-flow-neutral-evaluation-ui','authenticated-report-evaluation-export-ui','transaction-counts-unknown-and-definitions-ui','independent-transaction-daily-denominators','fixed-metrics-refresh-and-export','viewer-fixed-metrics-read-write-denied'],model_id:model.id,batch_id:batch.batch_id,dataset_id:dataset.id,target,job,report,evaluation,page_errors:errors},null,2));console.log('PASS actions: nine real browser flows');
 }catch(e){await page.screenshot({path:path.join(out,'actions-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
