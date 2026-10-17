// Real UI registration and ledger-derived diagnostics; synthetic data, no mocked reports.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {isDeepStrictEqual:equal}=require('util');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[],finalReads=[];page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().endsWith('/final-report'))finalReads.push(r.url());});
 const headers={Authorization:'Bearer '+token};
 async function post(p,data){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(!r.ok())throw Error(await r.text());return r.json();}
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 async function click(label,suffix){const w=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await page.getByRole('button',{name:label,exact:true}).click();const r=await w;if(!r.ok())throw Error(await r.text());return r.json();}
 async function finished(job){await expect.poll(async()=> (await get('/jobs/'+(job.job_id||job.id))).status,{timeout:60000}).toBe('SUCCEEDED');}
 try{
  const demo=await post('/datasets/demo',{});
  if(!demo)throw Error('Missing explicitly synthetic demo fixture');
  const raw=await (await page.request.get(base+'/api/v1/datasets/'+demo.id+'/rows',{headers})).json();
  const allowed=['symbol','date','open','high','low','close','volume','available_at','event_time','revision','trade_status','limit_up_price','limit_down_price','price_type','currency','volume_unit','company_action'];
  const rows=raw.items.map(row=>Object.fromEntries(allowed.map(key=>[key,row[key]])));
  const dates=[...new Set(rows.map(r=>r.date))].sort();
  for(const row of rows){row.limit_up_price=Number((row.high*1.2).toFixed(2));row.limit_down_price=Number((row.low*0.8).toFixed(2));row.volume=5000;}
  const calendar=[];
  for(let d=new Date(demo.start_date+'T00:00:00Z');d<=new Date(demo.end_date+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1)){
   for(const exchange of ['SH','SZ'])calendar.push({exchange,date:d.toISOString().slice(0,10),is_open:d.getUTCDay()!==0&&d.getUTCDay()!==6,available_at:'2024-01-01T00:00:00Z',reason:'Synthetic weekday calendar; not exchange evidence'});
  }
  const reference={name:'压力浏览器独立合成主数据日历',source:'browser-shadow-continuity-owned-synthetic-fixture',source_version:'cont21-continuity-v1',source_document:'fixture://browser-shadow-continuity-reference',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:demo.start_date,coverage_end:demo.end_date,calendar,instruments:demo.symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))};
  const refRequest=await page.request.post(base+'/api/v1/data/reference-versions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:reference});
  if(refRequest.status()!==201)throw Error(await refRequest.text());const ref=await refRequest.json();
  const dataset=await post('/datasets/import',{name:'压力研究独立合成完整日历',source:'browser-shadow-continuity-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  const end=d=>d+'T23:59:59.999999+08:00',span=(a,b)=>({start:dates[a],end:dates[b]});
  const body={name:'真实时间折叠浏览器验收',question:'仅用过去训练和验证信息是否产生可追溯的开发与最终诊断',hypothesis:'严格按预登记时间窗口，不通过最终测试挑选候选',model:{factors:['momentum','volatility'],lookback:3,horizon:1,candidate_alphas:[0.1,1]},plan:{id:'synthetic-stress-ui-folds',version:1,mode:'EXPANDING',refit_every_sessions:10,folds:[{fold_id:'fold-one',train:span(0,19),validation:span(22,29),test:span(32,39),refit_cutoff:end(dates[31])},{fold_id:'fold-two',train:span(0,29),validation:span(32,39),test:span(42,49),refit_cutoff:end(dates[41])}],final_holdout:span(60,69),evaluation_cutoff:end(dates[52]),final_evaluation_cutoff:end(dates[69]),embargo:{label_horizon_sessions:1,publish_delay_sessions:0}},uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:15,confidence:'0.95',minimum_sessions:20},method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',research_source:{kind:'USER_PROPOSAL',id:'synthetic-walkforward-ui',version:'1',known_at:new Date().toISOString()},max_seconds:30};
  const sample=JSON.parse(fs.readFileSync(path.join(__dirname,'../docs/continuation/cont11/engine/synthetic-example.json')));
  const policy=await post('/portfolio-policies',{...sample.policy,id:'cont21-continuity-synthetic-policy',allowed_symbols:dataset.symbols,top_n:2,cash_buffer:'0.10',max_weight:'0.60',max_participation:'0.10',slippage_bps:'2',valid_until:end(dates[79]),data_cutoff_time:'23:59'});
  const rules=await post('/portfolio-rules',{...sample.rules,id:'cont21-continuity-synthetic-fees',rules:[{...sample.rules.rules[0],symbols:dataset.symbols,effective_from:dates[0],effective_to:dates[79],available_at:'2024-01-01T00:00:00+08:00'}]});
  const account=await post('/research-account-snapshots',{...sample.account,id:'cont21-continuity-development-account',as_of:end(dates[32]),cash_cny:'100000.00'});
  const finalAccount=await post('/research-account-snapshots',{...sample.account,id:'cont21-continuity-final-account',as_of:end(dates[60]),cash_cny:'120000.00'});
  const actions=await post('/portfolio-actions',{id:'cont21-continuity-synthetic-empty-actions',version:1,source_version:'self-authored-cont21-continuity',synthetic:true,available_at:'2024-01-01T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:dates[0],coverage_end:dates[79],status:'COMPLETE'})),actions:[]});
  const flows=await post('/portfolio-flows',{id:'cont21-continuity-synthetic-empty-flows',version:1,synthetic:true,coverage_start:dates[0],coverage_end:dates[79],completeness:'COMPLETE',valuation_policy:'EXACT_SESSION_CLOSE',flows:[]});
  const exit={id:'cont21-continuity-explicit-no-exit',version:1,kind:'NONE',max_holding_sessions:null,drawdown_threshold:null,signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'},schedule={id:'cont21-continuity-schedule',version:1,rebalance_every_forecast_sessions:60,gap_policy:'KEEP_PENDING',cross_fold_policy:'CARRY',receivable_policy:'BLOCK_WHILE_RECEIVABLES',stale_policy:'BLOCK_REBALANCE',partial_universe_policy:'BLOCK_DAY',order_replace_policy:'KEEP_IDENTICAL_CANCEL_CHANGED'};
  const training=await post('/datasets/import',{name:'影子独立早期合成训练集',source:'browser-shadow-continuity-training-only',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows:rows.filter(r=>r.date<=dates[29])});
  const model=await post('/model-experiments',{name:'影子冻结模型合成训练',dataset_id:training.id,factors:['momentum'],lookback:2,horizon:1,candidate_alphas:[0.1,1]});
  await post('/model-experiments/'+model.id+'/runs',{});
  await expect.poll(async()=> (await get('/model-experiments/'+model.id)).status,{timeout:60000}).toBe('COMPLETED');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'日线影子运行',exact:true}).click();
  await expect(page.getByText('真实前向观察为 0 天',{exact:false})).toBeVisible();
  await page.getByLabel('影子账户名称',{exact:true}).fill('独立合成补跑账户');await page.getByLabel('影子运行模式',{exact:true}).selectOption('BACKFILL');await page.getByLabel('影子初始模拟现金 / 元',{exact:true}).fill('100000.00');
  const accountCreated=await click('创建独立影子账户','/shadow-accounts');
  const reportPolicy={enabled_periods:['DAILY','WEEKLY','MONTHLY'],timezone:'Asia/Shanghai',week_boundary:'MONDAY',month_boundary:'CALENDAR_MONTH',valuation_cutoff:'23:59:00',benchmark_id:null,fee_basis:'AFTER_COST',cashflow_method:'SEGMENTED_TWR',delivery_scope:'IN_APP'};
  await page.getByLabel(/^影子报告政策 JSON/).fill(JSON.stringify(reportPolicy));const published=await click('发布影子报告政策','/report-policies');
  await page.getByLabel('影子策略名称',{exact:true}).fill('每日补跑冻结策略');
  for(const [label,value] of [['已训练模型版本',model.id],['日线影子组合政策',policy.id],['日线影子费用规则',rules.id],['日线影子公司行为版本',actions.id],['日线影子资金流版本',flows.id],['日线影子参考日历',ref.id],['日线影子报告政策',published.id]])await page.getByLabel(label,{exact:true}).selectOption(value);
  const daily={start_date:dates[68],end_date:dates[72],scheduled_time:'23:59',latest_decision_time:'23:59',late_policy:'SKIP',max_data_age_seconds:3600,max_sessions:5};
  await page.getByLabel(/^每日运行日程 JSON/).fill(JSON.stringify(daily));await page.getByLabel(/^影子调仓协议 JSON/).fill(JSON.stringify(schedule));await page.getByLabel(/^影子退出协议 JSON/).fill(JSON.stringify(exit));
  const strategy=await click('冻结影子策略版本','/shadow-strategies');
  await page.getByLabel('影子观察快照',{exact:true}).selectOption(dataset.id);const observation=await click('登记影子观察快照','/shadow-observations');
  if(observation.strategy_version!==strategy.id||observation.snapshot_id!==dataset.id)throw Error('Observation differs from explicit selection');
  await page.getByLabel(/^影子补跑交易日/).fill(dates[68]);const first=await click('执行影子交易日','/shadow-runs');if(first.completion_state!=='COMPLETED')throw Error('First daily execution: '+JSON.stringify(first));
  await expect(page.getByRole('cell',{name:first.decision_id,exact:true})).toBeVisible();
  const repeat=await click('执行影子交易日','/shadow-runs');if(repeat.decision_id!==first.decision_id||repeat.id!==first.id)throw Error('Retry replaced business identity');
  await page.getByLabel(/^影子补跑交易日/).fill(dates[69]);const partial=await click('执行影子交易日','/shadow-runs');
  const before=partial.result?.account_state;
  if(!before?.pending_orders?.some(o=>o.filled_quantity>0&&o.remaining_quantity>0)||partial.result.evaluation.status!=='EXACT')throw Error('Fixture must build actual partially filled original orders');
  await page.getByLabel('影子控制原因',{exact:true}).fill('合成中断后核对原持仓与待执行订单');await click('暂停影子账户','/shadow-accounts/'+accountCreated.id+'/pause');
  await page.getByLabel(/^缺失会话核对截止日/).fill(dates[70]);const recovery=await click('核对缺失会话并保留暂停','/shadow-strategies/'+strategy.id+'/recover');
  if(recovery.account_id!==accountCreated.id||recovery.strategy_version!==strategy.id||recovery.account_remains_paused!==true||recovery.items.length!==1)throw Error('Recovery reset identity, resumed silently or wrong gap count');
  const gap=recovery.items[0],state=gap.result.account_state;
  if(gap.completion_state!=='RECONCILED_MISSING'||gap.actual_decision_at!==null||gap.decision_id!==null||!gap.recovered_at)throw Error('Recovery fabricated a historical decision');
  if(state.cash_cents!==before.cash_cents||!equal(state.pending_orders.map(o=>[o.order_id,o.quantity,o.filled_quantity,o.remaining_quantity,o.fee_cny]),before.pending_orders.map(o=>[o.order_id,o.quantity,o.filled_quantity,o.remaining_quantity,o.fee_cny])))throw Error('Missing day spent cash or changed original pending order/fee');
  if(gap.result.report.fills.some(f=>f.date===dates[70]))throw Error('Missing day fabricated fill');
  await expect(page.getByRole('cell',{name:'RECONCILED_MISSING',exact:true})).toBeVisible();await expect(page.getByRole('region',{name:'连续影子账户状态',exact:true})).toContainText('缺失日是记账核对');
  const pausedHealth=await get('/shadow-accounts/'+accountCreated.id+'/health');if(pausedHealth.paused!==true)throw Error('Recovery silently unpaused account');
  await click('恢复影子账户','/shadow-accounts/'+accountCreated.id+'/resume');
  await page.getByLabel(/^影子补跑交易日/).fill(dates[71]);const second=await click('执行影子交易日','/shadow-runs');
  if(second.completion_state!=='COMPLETED'||second.result?.reconciliation?.prior_prefix_unchanged!==true)throw Error('Current-day continuation lost ledger prefix');
  const resumedOrders=second.result.account_state.pending_orders;
  if(!resumedOrders.some(o=>before.pending_orders.some(p=>p.order_id===o.order_id&&o.filled_quantity>p.filled_quantity&&Number(o.fee_cny)>=Number(p.fee_cny))))throw Error('Original partial orders did not continue on resumed observed day');
  await page.getByLabel('影子报告日期',{exact:true}).fill(dates[70]);const report=await click('生成影子周期报告','/shadow-reports');if(report.content.complete_for_elapsed_sessions!==false||report.content.total_return!==null)throw Error('Gap report manufactured complete return');const review=await click('生成影子阶段评审','/shadow-reviews');if(review.content.effective_real_observation_days!==0||review.content.live_permission!==false)throw Error('Backfill review granted forward evidence');await expect(page.getByRole('cell',{name:review.id,exact:true})).toBeVisible();
  const health=await get('/shadow-accounts/'+accountCreated.id+'/health'),history=await get('/shadow-runs?strategy_version='+strategy.id);
  await page.getByText('日线影子健康状态',{exact:true}).click();await expect(page.getByText('已核验真实前向天数 0',{exact:false})).toBeVisible();if(health.effective_forward_days!==0||health.live_enabled!==false)throw Error('Synthetic run claimed real forward/live capability');
  if(history.items.filter(r=>r.completion_state==='COMPLETED').length!==3)throw Error('Expected three observed runs plus one missing reconciliation');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(out,'shadow-continuity-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['real-partial-fill-and-stable-original-account-ui','paused-missing-session-reconciliation-no-backdated-fill-ui','resume-original-pending-orders-and-excluded-real-observation-report-ui'],account:accountCreated,strategy_id:strategy.id,first,partial,recovery,second,report,review,health,page_errors:errors},null,2));console.log('PASS shadow continuity: three real browser flows');
 }catch(e){await page.screenshot({path:path.join(out,'shadow-continuity-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
