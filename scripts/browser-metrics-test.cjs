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
  const reference={name:'指标浏览器独立合成主数据日历',source:'browser-metrics-owned-synthetic-fixture',source_version:'cont17-metrics-v1',source_document:'fixture://browser-metrics-reference',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:demo.start_date,coverage_end:demo.end_date,calendar,instruments:demo.symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))};
  const refRequest=await page.request.post(base+'/api/v1/data/reference-versions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:reference});
  if(refRequest.status()!==201)throw Error(await refRequest.text());const ref=await refRequest.json();
  const dataset=await post('/datasets/import',{name:'指标研究独立合成完整日历',source:'browser-metrics-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  const end=d=>d+'T23:59:59.999999+08:00',span=(a,b)=>({start:dates[a],end:dates[b]});
  const body={name:'真实时间折叠浏览器验收',question:'仅用过去训练和验证信息是否产生可追溯的开发与最终诊断',hypothesis:'严格按预登记时间窗口，不通过最终测试挑选候选',model:{factors:['momentum','volatility'],lookback:3,horizon:1,candidate_alphas:[0.1,1]},plan:{id:'synthetic-metrics-ui-folds',version:1,mode:'EXPANDING',refit_every_sessions:10,folds:[{fold_id:'fold-one',train:span(0,19),validation:span(22,29),test:span(32,39),refit_cutoff:end(dates[31])},{fold_id:'fold-two',train:span(0,29),validation:span(32,39),test:span(42,49),refit_cutoff:end(dates[41])}],final_holdout:span(60,69),evaluation_cutoff:end(dates[52]),final_evaluation_cutoff:end(dates[69]),embargo:{label_horizon_sessions:1,publish_delay_sessions:0}},uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:15,confidence:'0.95',minimum_sessions:20},method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',research_source:{kind:'USER_PROPOSAL',id:'synthetic-walkforward-ui',version:'1',known_at:new Date().toISOString()},max_seconds:30};
  const sample=JSON.parse(fs.readFileSync(path.join(__dirname,'../docs/continuation/cont11/engine/synthetic-example.json')));
  const policy=await post('/portfolio-policies',{...sample.policy,id:'cont17-metrics-synthetic-policy',allowed_symbols:dataset.symbols,top_n:2,cash_buffer:'0.10',max_weight:'0.60',max_participation:'0.10',slippage_bps:'2',valid_until:end(dates[79]),data_cutoff_time:'23:59'});
  const rules=await post('/portfolio-rules',{...sample.rules,id:'cont17-metrics-synthetic-fees',rules:[{...sample.rules.rules[0],symbols:dataset.symbols,effective_from:dates[0],effective_to:dates[79],available_at:'2024-01-01T00:00:00+08:00'}]});
  const account=await post('/research-account-snapshots',{...sample.account,id:'cont17-metrics-development-account',as_of:end(dates[32]),cash_cny:'100000.00'});
  const finalAccount=await post('/research-account-snapshots',{...sample.account,id:'cont17-metrics-final-account',as_of:end(dates[60]),cash_cny:'120000.00'});
  const actions=await post('/portfolio-actions',{id:'cont17-metrics-synthetic-empty-actions',version:1,source_version:'self-authored-cont17-metrics',synthetic:true,available_at:'2024-01-01T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:dates[0],coverage_end:dates[79],status:'COMPLETE'})),actions:[]});
  const flows=await post('/portfolio-flows',{id:'cont17-metrics-synthetic-empty-flows',version:1,synthetic:true,coverage_start:dates[0],coverage_end:dates[79],completeness:'COMPLETE',valuation_policy:'EXACT_SESSION_CLOSE',flows:[]});
  const exit={id:'cont17-metrics-explicit-no-exit',version:1,kind:'NONE',max_holding_sessions:null,drawdown_threshold:null,signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'},schedule={id:'cont17-metrics-schedule',version:1,rebalance_every_forecast_sessions:2,gap_policy:'KEEP_PENDING',cross_fold_policy:'CARRY',receivable_policy:'BLOCK_WHILE_RECEIVABLES',stale_policy:'BLOCK_REBALANCE',partial_universe_policy:'BLOCK_DAY',order_replace_policy:'KEEP_IDENTICAL_CANCEL_CHANGED'};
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
  const metrics={frequency:'DAILY_SESSION',periods_per_year:240,minimum_observations:15,annualization_method:'GEOMETRIC_PERIOD_COUNT',volatility_scaling:'SQRT_PERIODS'};
  const plan=await click('登记不可变滚动研究计划','/walk-forward-plans');
  if(!equal(plan.content.config.metrics,metrics))throw Error('Frozen metrics differ from visible explicit settings');const development=await click('运行开发折叠','/walk-forward-plans/'+plan.id+'/development-runs');await finished(development);
  const dev=await get('/walk-forward-plans/'+plan.id+'/development-report');if(dev.content.folds?.length!==2||dev.content.folds.some(f=>f.status!=='COMPLETED')||dev.content.final_holdout.status!=='SEALED_FOR_SELECTION'||dev.content.coverage.final_labels_read!==false)throw Error('Actual chronological folds or sealed holdout contract missing');
  if(!equal(plan.content.config.portfolio,portfolio))throw Error('Frozen portfolio protocol differs from explicitly chosen inputs');
  const dp=dev.content.portfolio;if(!dp?.protocol_sha256||!dp.prediction_batches?.length)throw Error('Missing real OOS portfolio chain');
  for(const arm of ['candidate','equal_weight','cash'])if(!dp.arms[arm]?.evaluation)throw Error('Missing independent arm evaluation: '+arm);
  for(const arm of ['candidate','equal_weight','cash']){
   const metric=dp.comparison.metrics_by_arm[arm];
   if(!equal(metric.config,metrics)||metric.decision!=='INCONCLUSIVE'||metric.metrics.annualized_return.status!=='AVAILABLE_DIAGNOSTIC')throw Error('Development metric unavailable or changed config: '+arm);
   const region=page.getByRole('region',{name:arm+'日线收益指标',exact:true});
   await expect(region).toBeVisible({timeout:12000});await expect(region).toContainText('DAILY_SESSION');await expect(region).toContainText('每年期数 240');await expect(region).toContainText('最少日收益样本 15');await expect(region).toContainText('市场指数信息比率不可计算：尚未固定有授权的全收益市场基准');
   const row=region.getByRole('row').filter({has:page.getByRole('cell',{name:'年化收益（比例）',exact:true})});
   await expect(row.getByRole('cell').nth(1)).toHaveText(metric.metrics.annualized_return.value);
   await expect(row.getByRole('cell').nth(2)).toHaveText(String(metric.metrics.annualized_return.sample_size));
  }
  await expect(page.getByRole('region',{name:'equal_weight日线收益指标',exact:true})).toContainText('不可计算：分母为零');
  const dr=dp.arms.candidate.report;if(!dr.fills?.length||!dr.nav.some(n=>n.positions?.some(p=>p.total_qty>0))||Number(dr.metrics.total_fees_cny)<=0)throw Error('Expected actual positions, fills and nonzero explicitly assumed fees');
  if(dr.ledger.filter(e=>e.event_type==='INITIAL_CASH').length!==1)throw Error('Continuous development ledger reset initial cash');
  if(!dp.arms.candidate.boundaries?.length)throw Error('Missing cross-fold account boundary evidence');
  const crossing=dp.arms.candidate.boundaries.find(b=>b.fold_id==='fold-two');if(!crossing||!Object.values(crossing.quantities).some(q=>q>0))throw Error('No actual positions carried into second fold');
  const prefix=dr.ledger.slice(0,crossing.ledger_event_count),cashCents=prefix.reduce((sum,e)=>sum+e.cash_delta_cents,0);if(cashCents!==crossing.cash_cents)throw Error('Cross-fold boundary cash does not reconcile with one continuous ledger');
  for(const [symbol,quantity] of Object.entries(crossing.quantities)){const actual=prefix.filter(e=>e.symbol===symbol).reduce((sum,e)=>sum+e.quantity_delta,0);if(actual!==quantity)throw Error('Cross-fold shares do not reconcile for '+symbol);}
  if(!dp.arms.candidate.boundaries.some(b=>b.status==='GAP_KEEP_PENDING'))throw Error('Expected honest gap carry evidence');
  await expect(page.getByText('连续成本后组合与独立评价',{exact:true})).toBeVisible();
  const policyAfter=await get('/portfolio-policies/'+policy.id);if(!equal(policyAfter.content,policy.content))throw Error('Development mutated frozen policy');
  if(finalReads.length)throw Error('UI prefetched final report before explicit release');
  await expect(page.getByText('开发折叠实际报告',{exact:true})).toBeVisible({timeout:12000});await page.getByRole('button',{name:'核对本次开发报告并准备冻结',exact:true}).click();await page.getByLabel('冻结验证选择的理由',{exact:true}).fill('仅冻结最后折叠验证选择，不依测试赢家改选');
  const selection=await click('冻结最后折叠验证选择','/walk-forward-plans/'+plan.id+'/selections');if(finalReads.length)throw Error('Selection silently read final report');
  await expect(page.getByRole('button',{name:'明确请求最终保留集评价',exact:true})).toBeEnabled({timeout:10000});const finalJob=await click('明确请求最终保留集评价','/walk-forward-plans/'+plan.id+'/final-evaluations');await finished(finalJob);const finalJobPublic=await get('/jobs/'+(finalJob.job_id||finalJob.id));if(finalJobPublic.result?.heldout_metrics!=='EXPLICIT_FINAL_REPORT_REQUIRED'||'predictions' in finalJobPublic.result)throw Error('Generic job leaked final metrics');if(finalReads.length)throw Error('Final job completion silently fetched final metrics');
  const requested=page.waitForResponse(r=>r.url().endsWith('/walk-forward-plans/'+plan.id+'/final-report')&&r.request().method()==='GET');await page.getByRole('button',{name:'读取已公开最终报告',exact:true}).click();const response=await requested;if(!response.ok())throw Error(await response.text());const finalReport=await response.json();if(finalReport.content.model_sha256!==selection.content.model_sha256||finalReport.content.refit_performed!==false||finalReport.content.selection_performed!==false)throw Error('Final evaluation refit/reselected or changed frozen model');await expect(page.getByText('显式读取的最终报告',{exact:true})).toBeVisible();
  const fp=finalReport.content.portfolio;if(!fp?.arms?.candidate?.evaluation||fp.protocol_sha256!==dp.protocol_sha256||fp.final_account_policy!=='INDEPENDENT_PREREGISTERED_ACCOUNT')throw Error('Final portfolio does not bind fixed protocol and separate account');
  for(const arm of ['candidate','equal_weight','cash']){
   const metric=fp.comparison.metrics_by_arm[arm];
   if(!equal(metric.config,metrics)||metric.metrics.annualized_return.reason!=='INSUFFICIENT_SAMPLE'||metric.metrics.annualized_return.value!==null)throw Error('Final small sample got annualized or mutated preregistration');
   const region=page.getByRole('region',{name:arm+'日线收益指标',exact:true}).last();
   await expect(region).toContainText('不可计算：样本不足');
   const row=region.getByRole('row').filter({has:page.getByRole('cell',{name:'年化收益（比例）',exact:true})});
   await expect(row.getByRole('cell').nth(2)).toHaveText(String(metric.metrics.annualized_return.sample_size));
  }
  if(Number(fp.arms.candidate.report.metrics.initial_nav_cny)!==120000)throw Error('Final account inherited development wealth');
  const detail=await get('/walk-forward-plans/'+plan.id),lineage=await get('/walk-forward-plans/'+plan.id+'/lineage');
  const renamed=await post('/walk-forward-plans',{...body,name:'同窗口改名不能洗白',plan:{...body.plan,id:'synthetic-renamed-ui'},dataset_id:dataset.id,research_view_id:null,portfolio});const renamedDetail=await get('/walk-forward-plans/'+renamed.id);if(renamedDetail.access_state.overlapping_final_reservations<1||renamedDetail.access_state.assessment!=='PREVIOUSLY_EXPOSED_EXPLORATORY'||renamedDetail.access_state.fresh_unbiased_evidence!==false)throw Error('Renaming laundered exposed holdout');
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'显式下载滚动研究证据包',exact:true}).click();const filename=path.join(out,'metrics-bundle.json');await(await download).saveAs(filename);const bundle=JSON.parse(fs.readFileSync(filename));if(bundle.raw_data_exported!==false||!equal(bundle.final_report.content,finalReport.content)||!equal(bundle.development_report.content,dev.content))throw Error('Bundle differs from actual immutable reports');
  await post('/data/snapshots/'+dataset.id+'/withdraw',{reason:'滚动研究合成撤回验证',expected_sha256:dataset.sha256});await expect(page.getByText('BLOCKED：依赖已撤回，禁止新的开发或最终评价',{exact:false})).toBeVisible({timeout:12000});const after=await get('/walk-forward-plans/'+plan.id+'/final-report');if(!equal(after.content,finalReport.content))throw Error('Withdrawal rewrote historical final result');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(out,'metrics-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['explicit-daily-metrics-preregistration-ui','authoritative-development-metrics-and-zero-denominator-ui','explicit-final-small-sample-and-immutable-bundle-ui'],plan,development_report:dev,selection,final_report:finalReport,detail,lineage,renamed_detail:renamedDetail,withdrawn_final:after,ui_final_reads:finalReads,page_errors:errors},null,2));console.log('PASS metrics: three real UI flows');
 }catch(e){await page.screenshot({path:path.join(out,'metrics-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
