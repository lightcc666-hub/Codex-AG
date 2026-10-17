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
  for(const row of rows){row.limit_up_price=Number((row.high*1.2).toFixed(2));row.limit_down_price=Number((row.low*0.8).toFixed(2));row.volume=1000000;}
  const calendar=[];
  for(let d=new Date(demo.start_date+'T00:00:00Z');d<=new Date(demo.end_date+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1)){
   for(const exchange of ['SH','SZ'])calendar.push({exchange,date:d.toISOString().slice(0,10),is_open:d.getUTCDay()!==0&&d.getUTCDay()!==6,available_at:'2024-01-01T00:00:00Z',reason:'Synthetic weekday calendar; not exchange evidence'});
  }
  const reference={name:'压力浏览器独立合成主数据日历',source:'browser-stress-owned-synthetic-fixture',source_version:'cont18-stress-v1',source_document:'fixture://browser-stress-reference',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:demo.start_date,coverage_end:demo.end_date,calendar,instruments:demo.symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))};
  const refRequest=await page.request.post(base+'/api/v1/data/reference-versions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:reference});
  if(refRequest.status()!==201)throw Error(await refRequest.text());const ref=await refRequest.json();
  const dataset=await post('/datasets/import',{name:'压力研究独立合成完整日历',source:'browser-stress-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  const end=d=>d+'T23:59:59.999999+08:00',span=(a,b)=>({start:dates[a],end:dates[b]});
  const body={name:'真实时间折叠浏览器验收',question:'仅用过去训练和验证信息是否产生可追溯的开发与最终诊断',hypothesis:'严格按预登记时间窗口，不通过最终测试挑选候选',model:{factors:['momentum','volatility'],lookback:3,horizon:1,candidate_alphas:[0.1,1]},plan:{id:'synthetic-stress-ui-folds',version:1,mode:'EXPANDING',refit_every_sessions:10,folds:[{fold_id:'fold-one',train:span(0,19),validation:span(22,29),test:span(32,39),refit_cutoff:end(dates[31])},{fold_id:'fold-two',train:span(0,29),validation:span(32,39),test:span(42,49),refit_cutoff:end(dates[41])}],final_holdout:span(60,69),evaluation_cutoff:end(dates[52]),final_evaluation_cutoff:end(dates[69]),embargo:{label_horizon_sessions:1,publish_delay_sessions:0}},uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:15,confidence:'0.95',minimum_sessions:20},method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',research_source:{kind:'USER_PROPOSAL',id:'synthetic-walkforward-ui',version:'1',known_at:new Date().toISOString()},max_seconds:30};
  const sample=JSON.parse(fs.readFileSync(path.join(__dirname,'../docs/continuation/cont11/engine/synthetic-example.json')));
  const policy=await post('/portfolio-policies',{...sample.policy,id:'cont18-stress-synthetic-policy',allowed_symbols:dataset.symbols,top_n:2,cash_buffer:'0.10',max_weight:'0.60',max_participation:'0.10',slippage_bps:'2',valid_until:end(dates[79]),data_cutoff_time:'23:59'});
  const rules=await post('/portfolio-rules',{...sample.rules,id:'cont18-stress-synthetic-fees',rules:[{...sample.rules.rules[0],symbols:dataset.symbols,effective_from:dates[0],effective_to:dates[79],available_at:'2024-01-01T00:00:00+08:00'}]});
  const account=await post('/research-account-snapshots',{...sample.account,id:'cont18-stress-development-account',as_of:end(dates[32]),cash_cny:'100000.00'});
  const finalAccount=await post('/research-account-snapshots',{...sample.account,id:'cont18-stress-final-account',as_of:end(dates[60]),cash_cny:'120000.00'});
  const actions=await post('/portfolio-actions',{id:'cont18-stress-synthetic-empty-actions',version:1,source_version:'self-authored-cont18-stress',synthetic:true,available_at:'2024-01-01T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:dates[0],coverage_end:dates[79],status:'COMPLETE'})),actions:[]});
  const flows=await post('/portfolio-flows',{id:'cont18-stress-synthetic-empty-flows',version:1,synthetic:true,coverage_start:dates[0],coverage_end:dates[79],completeness:'COMPLETE',valuation_policy:'EXACT_SESSION_CLOSE',flows:[]});
  const exit={id:'cont18-stress-explicit-no-exit',version:1,kind:'NONE',max_holding_sessions:null,drawdown_threshold:null,signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'},schedule={id:'cont18-stress-schedule',version:1,rebalance_every_forecast_sessions:2,gap_policy:'KEEP_PENDING',cross_fold_policy:'CARRY',receivable_policy:'BLOCK_WHILE_RECEIVABLES',stale_policy:'BLOCK_REBALANCE',partial_universe_policy:'BLOCK_DAY',order_replace_policy:'KEEP_IDENTICAL_CANCEL_CHANGED'};
  const portfolio={policy_id:policy.id,rules_id:rules.id,development_account_id:account.id,final_account_id:finalAccount.id,action_version_id:actions.id,flow_version_id:flows.id,exit_policy:exit,schedule};
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'AI 研究',exact:true}).click();
  await page.getByLabel(/^滚动研究原始快照/).selectOption(dataset.id);await page.getByRole('textbox',{name:/^滚动研究计划 JSON/}).fill(JSON.stringify(body));
  await page.getByLabel('绑定成本后连续组合协议',{exact:true}).check();
  for(const [label,value] of [['滚动组合政策版本',policy.id],['滚动费用规则版本',rules.id],['开发期独立初始账户',account.id],['最终期独立初始账户',finalAccount.id],['滚动公司行为覆盖版本',actions.id],['滚动模拟资金流版本',flows.id]])await page.getByLabel(new RegExp('^'+label)).selectOption(value);
  await page.getByLabel('滚动退出政策 JSON',{exact:false}).fill(JSON.stringify(exit));await page.getByLabel('滚动调仓协议 JSON',{exact:false}).fill(JSON.stringify(schedule));
  await expect(page.getByLabel('预登记日线收益指标协议',{exact:true})).not.toBeChecked();
  await page.getByLabel('预登记日线收益指标协议',{exact:true}).check();
  await expect(page.getByLabel(/^每年交易期数/)).toHaveValue('252');
  await page.getByLabel(/^每年交易期数/).fill('240');
  await page.getByLabel(/^指标最少日收益样本数/).fill('15');
  const stress={fee_multiplier:'2',slippage_add_bps:'10',execution_delay_sessions:1,participation_multiplier:'0.5',missing_session_offset:2,missing_session_count:1,concentration_top_n:1,concentration_max_weight:'1',limit_down_session_offset:3,limit_down_session_count:2,limit_down_daily_fraction:'0.1'};
  const governance={candidate_ids:['fold-one:alpha:0.10000000000000001','fold-one:alpha:1','fold-two:alpha:0.10000000000000001','fold-two:alpha:1'],primary_metric:'validation_mse',search_budget:4,prior_screening_attempts:0,correction_method:'NO_SIGNIFICANCE_CLAIM',rationale:'Explicit complete candidate family; no significance or live claim'};
  await page.getByLabel('预登记六类压力矩阵',{exact:true}).check();await page.getByLabel(/^压力矩阵协议 JSON/).fill(JSON.stringify(stress));
  await page.getByLabel('预登记候选尝试治理',{exact:true}).check();await page.getByLabel(/^候选尝试治理 JSON/).fill(JSON.stringify(governance));
  const metrics={frequency:'DAILY_SESSION',periods_per_year:240,minimum_observations:15,annualization_method:'GEOMETRIC_PERIOD_COUNT',volatility_scaling:'SQRT_PERIODS'};
  const plan=await click('登记不可变滚动研究计划','/walk-forward-plans');
  if(!equal(plan.content.config.metrics,metrics))throw Error('Frozen metrics differ from visible explicit settings');const development=await click('运行开发折叠','/walk-forward-plans/'+plan.id+'/development-runs');await finished(development);
  const dev=await get('/walk-forward-plans/'+plan.id+'/development-report');if(dev.content.folds?.length!==2||dev.content.folds.some(f=>f.status!=='COMPLETED')||dev.content.final_holdout.status!=='SEALED_FOR_SELECTION'||dev.content.coverage.final_labels_read!==false)throw Error('Actual chronological folds or sealed holdout contract missing');
  if(!equal(plan.content.config.portfolio,portfolio))throw Error('Frozen portfolio protocol differs from explicitly chosen inputs');
  if(!equal(plan.content.config.stress,stress)||!equal(plan.content.config.governance,governance))throw Error('Visible stress/governance parameters not frozen');
  const matrix=dev.content.portfolio?.stress;
  if(matrix?.cases?.length!==7||matrix.decision!=='INCONCLUSIVE'||matrix.cases.some(c=>c.decision!=='INCONCLUSIVE'))throw Error('Missing full diagnostic stress matrix');
  const region=page.getByRole('region',{name:'合成压力矩阵结果',exact:true});await expect(region).toBeVisible({timeout:12000});
  for(const c of matrix.cases){const row=region.getByRole('row').filter({has:page.getByRole('cell',{name:c.case,exact:true})});await expect(row).toContainText(c.status);await expect(row).toContainText('INCONCLUSIVE');}
  const detail=await get('/walk-forward-plans/'+plan.id);if(detail.governance?.registered_attempt_count!==4||detail.governance.budget_remaining!==0)throw Error('Governance did not preserve all four candidate attempts');
  const governanceRegion=page.getByRole('region',{name:'候选尝试治理账本',exact:true});await expect(governanceRegion).toContainText('总试验数 4',{timeout:12000});
  if(finalReads.length)throw Error('UI read final holdout without explicit request');
  const downloading=page.waitForEvent('download');await page.getByRole('button',{name:'下载开发期合成账本重建包',exact:true}).click();const file=path.join(out,'stress-ledger-replay.json');await(await downloading).saveAs(file);
  const replay=JSON.parse(fs.readFileSync(file));if(!replay.bundle||!replay.bundle_sha256||replay.bundle.synthetic!==true)throw Error('Missing self-contained synthetic replay envelope');
  if(finalReads.length)throw Error('Development download accessed final report');
  const rejected=await page.request.post(base+'/api/v1/walk-forward-plans/'+plan.id+'/development-runs',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:{}});
  if(!rejected.ok())throw Error('Repeated immutable development request failed: '+rejected.status());const repeated=await rejected.json();if((repeated.job_id||repeated.id)!==(development.job_id||development.id))throw Error('Repeated request created a new logical attempt');
  const after=await get('/walk-forward-plans/'+plan.id);if(after.governance.registered_attempt_count!==4||after.governance.total_trial_count!==4)throw Error('Idempotent repeat altered retained attempt count');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(out,'stress-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['explicit-stress-and-complete-candidate-family-registration-ui','seven-case-ledger-stress-and-all-attempts-ui','development-replay-download-without-final-exposure-and-idempotent-attempt-retention'],plan_id:plan.id,stress_cases:matrix.cases.map(c=>({case:c.case,status:c.status,effect_by_arm:c.effect_by_arm,decision:c.decision})),governance:after.governance,bundle_sha256:replay.bundle_sha256,ui_final_reads:finalReads,page_errors:errors},null,2));console.log('PASS stress: three real browser flows');
 }catch(e){await page.screenshot({path:path.join(out,'stress-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
