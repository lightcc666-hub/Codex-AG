// CONT43 self-contained synthetic fixture + actual DEVELOPMENT worker + report UI. No FINAL access.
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
  const reference={name:'浏览器合成主数据日历',source:'cont43-self-authored-report-fixture',source_version:'cont43-report-v1',source_document:'fixture://cont43-report-reference',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:demo.start_date,coverage_end:demo.end_date,calendar,instruments:demo.symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))};
  const refRequest=await page.request.post(base+'/api/v1/data/reference-versions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:reference});
  if(refRequest.status()!==201)throw Error(await refRequest.text());const ref=await refRequest.json();
  const dataset=await post('/datasets/import',{name:'CONT43自著报告合成完整日历',source:'cont43-self-authored-report-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  const end=d=>d+'T23:59:59.999999+08:00',span=(a,b)=>({start:dates[a],end:dates[b]});
  const body={name:'CONT43自足报告开发期验收',question:'仅用过去训练和验证信息是否产生可追溯的开发与最终诊断',hypothesis:'严格按预登记时间窗口，不通过最终测试挑选候选',model:{factors:['momentum','volatility'],lookback:3,horizon:1,candidate_alphas:[0.1,1]},plan:{id:'synthetic-ui-folds',version:1,mode:'EXPANDING',refit_every_sessions:10,folds:[{fold_id:'fold-one',train:span(0,19),validation:span(22,29),test:span(32,39),refit_cutoff:end(dates[31])},{fold_id:'fold-two',train:span(0,29),validation:span(32,39),test:span(42,49),refit_cutoff:end(dates[41])}],final_holdout:span(60,69),evaluation_cutoff:end(dates[52]),final_evaluation_cutoff:end(dates[69]),embargo:{label_horizon_sessions:1,publish_delay_sessions:0}},uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:15,confidence:'0.95',minimum_sessions:20},method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',research_source:{kind:'USER_PROPOSAL',id:'synthetic-walkforward-ui',version:'1',known_at:new Date().toISOString()},max_seconds:30};
  const sample=JSON.parse(fs.readFileSync(path.join(__dirname,'../docs/continuation/cont11/engine/synthetic-example.json')));
  const policy=await post('/portfolio-policies',{...sample.policy,id:'cont43-synthetic-policy',allowed_symbols:dataset.symbols,top_n:2,cash_buffer:'0.10',max_weight:'0.60',max_participation:'0.10',slippage_bps:'2',valid_until:end(dates[79]),data_cutoff_time:'23:59'});
  const rules=await post('/portfolio-rules',{...sample.rules,id:'cont43-synthetic-fees',rules:[{...sample.rules.rules[0],symbols:dataset.symbols,effective_from:dates[0],effective_to:dates[79],available_at:'2024-01-01T00:00:00+08:00'}]});
  const account=await post('/research-account-snapshots',{...sample.account,id:'cont43-development-account',as_of:end(dates[32]),cash_cny:'100000.00'});
  const finalAccount=await post('/research-account-snapshots',{...sample.account,id:'cont43-final-account',as_of:end(dates[60]),cash_cny:'120000.00'});
  const actions=await post('/portfolio-actions',{id:'cont43-synthetic-empty-actions',version:1,source_version:'self-authored-cont43',synthetic:true,available_at:'2024-01-01T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:dates[0],coverage_end:dates[79],status:'COMPLETE'})),actions:[]});
  const flows=await post('/portfolio-flows',{id:'cont43-synthetic-empty-flows',version:1,synthetic:true,coverage_start:dates[0],coverage_end:dates[79],completeness:'COMPLETE',valuation_policy:'EXACT_SESSION_CLOSE',flows:[]});
  const exit={id:'cont43-explicit-no-exit',version:1,kind:'NONE',max_holding_sessions:null,drawdown_threshold:null,signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'},schedule={id:'cont43-schedule',version:1,rebalance_every_forecast_sessions:2,gap_policy:'KEEP_PENDING',cross_fold_policy:'CARRY',receivable_policy:'BLOCK_WHILE_RECEIVABLES',stale_policy:'BLOCK_REBALANCE',partial_universe_policy:'BLOCK_DAY',order_replace_policy:'KEEP_IDENTICAL_CANCEL_CHANGED'};
  const portfolio={policy_id:policy.id,rules_id:rules.id,development_account_id:account.id,final_account_id:finalAccount.id,action_version_id:actions.id,flow_version_id:flows.id,exit_policy:exit,schedule};
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'AI 研究',exact:true}).click();
  await page.getByLabel(/^滚动研究原始快照/).selectOption(dataset.id);await page.getByRole('textbox',{name:/^滚动研究计划 JSON/}).fill(JSON.stringify(body));
  await page.getByLabel('绑定成本后连续组合协议',{exact:true}).check();
  for(const [label,value] of [['滚动组合政策版本',policy.id],['滚动费用规则版本',rules.id],['开发期独立初始账户',account.id],['最终期独立初始账户',finalAccount.id],['滚动公司行为覆盖版本',actions.id],['滚动模拟资金流版本',flows.id]])await page.getByLabel(new RegExp('^'+label)).selectOption(value);
  await page.getByLabel('滚动退出政策 JSON',{exact:false}).fill(JSON.stringify(exit));await page.getByLabel('滚动调仓协议 JSON',{exact:false}).fill(JSON.stringify(schedule));
  const plan=await click('登记不可变滚动研究计划','/walk-forward-plans');const development=await click('运行开发折叠','/walk-forward-plans/'+plan.id+'/development-runs');await finished(development);
  const dev=await get('/walk-forward-plans/'+plan.id+'/development-report');if(dev.content.folds?.length!==2||dev.content.folds.some(f=>f.status!=='COMPLETED')||dev.content.final_holdout.status!=='SEALED_FOR_SELECTION'||dev.content.coverage.final_labels_read!==false)throw Error('Actual chronological folds or sealed holdout contract missing');
  if(!equal(plan.content.config.portfolio,portfolio))throw Error('Frozen portfolio protocol differs from explicitly chosen inputs');
  const dp=dev.content.portfolio;if(!dp?.protocol_sha256||!dp.prediction_batches?.length)throw Error('Missing real OOS portfolio chain');
  for(const arm of ['candidate','equal_weight','cash'])if(!dp.arms[arm]?.evaluation)throw Error('Missing independent arm evaluation: '+arm);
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

  const region=page.getByRole('heading',{name:'开发期日周月研究报告',exact:true});await expect(region).toBeVisible();
  await page.getByText('登记外部报告参考序列',{exact:true}).click();
  await page.getByLabel('外部参考名称',{exact:true}).fill('CONT43人工合成参考');await page.getByLabel('外部参考来源',{exact:true}).fill('self-authored-cont43-synthetic-reference');
  await page.getByLabel('参考序列 CSV',{exact:true}).fill('date,daily_return,available_at\n'+dates.slice(33,50).map(d=>d+',0.001,'+d+'T15:00:00+08:00').join('\n'));
  const referenceSeries=await click('登记报告基准序列','/research-report-benchmarks');if(!referenceSeries.id)throw Error('Missing fixed reference identity');
  await page.getByLabel('报告收益展示口径',{exact:true}).selectOption('BEFORE_FEES_DIAGNOSTIC');
  await page.getByLabel('报告基准类型',{exact:true}).selectOption('EQUAL_WEIGHT');
  await click('保存报告政策版本','/research-report-policies');
  await page.getByLabel('绑定报告政策理由',{exact:true}).fill('CONT43固定费用诊断与同源对照');await page.getByRole('button',{name:'核对最新报告政策基线',exact:true}).click();await expect(page.getByRole('button',{name:'绑定报告政策',exact:true})).toBeEnabled();await click('绑定报告政策','/walk-forward-plans/'+plan.id+'/report-policy');
  await page.getByLabel('报告区间日期',{exact:true}).fill(dates[49]);await page.getByLabel('报告周期',{exact:true}).selectOption('MONTHLY');
  const preview=await click('预览覆盖与固定来源','/research-reports/preview');
  await expect(page.getByRole('region',{name:'报告预览'})).toContainText('本报告选择：税费前诊断');
  await page.getByLabel('确认固定报告来源与覆盖',{exact:true}).check();const report=await click('生成或复用固定报告','/research-reports');
  const view=page.getByRole('region',{name:'已保存研究报告'});await expect(view).toContainText('持仓周期统计');await expect(view).toContainText('正式成本后收益');await expect(view).toContainText('退出触发、成交与受阻');await expect(view).toContainText('NOT_GRANTED_BY_REPORT');
  if(!report.content.analysis?.positions?.summary||report.content.analysis.return_views.selected_basis!=='BEFORE_FEES_DIAGNOSTIC')throw Error('Missing actual analysis');
  await page.getByLabel('月评审发现',{exact:true}).fill('持仓与成本后净值仍需后续研究，不能授权交易');await page.getByLabel('月评审下一步',{exact:true}).fill('核查退出受阻与未闭合周期');await page.getByLabel('月评审理由',{exact:true}).fill('固定月报人工观察');await page.getByRole('button',{name:'核对最新月评审基线',exact:true}).click();await expect(page.getByRole('button',{name:'追加月度评审',exact:true})).toBeEnabled();
  const first=await click('追加月度评审','/research-reports/'+report.id+'/monthly-reviews');if(first.items.length!==1)throw Error('Monthly history missing');
  // Freeze UI draft head, then simulate a second authorized reviewer appending first.
  await page.getByRole('button',{name:'核对最新月评审基线',exact:true}).click();await expect(page.getByRole('button',{name:'追加月度评审',exact:true})).toBeEnabled();
  await post('/research-reports/'+report.id+'/monthly-reviews',{expected_head_sha256:first.head_sha256,assessment:'NEEDS_INVESTIGATION',findings:'并发观察',next_actions:'保留历史核对',reason:'并发评审验证'});
  const conflict=page.waitForResponse(r=>r.url().endsWith('/monthly-reviews')&&r.request().method()==='POST');await page.getByRole('button',{name:'追加月度评审',exact:true}).click();if((await conflict).status()!==409)throw Error('Stale review head accepted');await expect(page.getByRole('button',{name:'追加月度评审',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'核对最新月评审基线',exact:true}).click();await expect(page.getByRole('button',{name:'追加月度评审',exact:true})).toBeEnabled();const final=await click('追加月度评审','/research-reports/'+report.id+'/monthly-reviews');if(final.items.length!==3)throw Error('Review append missing');
  const dl=page.waitForEvent('download');await page.getByRole('button',{name:'下载开发期报告整链重建包',exact:true}).click();const filename=path.join(out,'cont43-report-bundle.json');await(await dl).saveAs(filename);
  const viewer=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).viewer;const denied=await page.request.post(base+'/api/v1/research-reports/'+report.id+'/monthly-reviews',{headers:{Authorization:'Bearer '+viewer,'Idempotency-Key':crypto.randomUUID()},data:{expected_head_sha256:final.head_sha256,assessment:'OBSERVATION_ONLY',findings:'禁止越权',next_actions:'仅读取',reason:'权限验证'}});if(denied.status()!==403)throw Error('Viewer review allowed');
  await page.reload();await page.getByRole('link',{name:'AI 研究',exact:true}).click();await page.getByRole('button',{name:plan.id,exact:true}).click();await page.getByRole('button',{name:'读取报告 '+report.id,exact:true}).click();await expect(page.getByRole('region',{name:'月度研究评审'})).toContainText('并发观察');
  const after=await get('/research-reports/'+report.id);if(!equal(after.content,report.content))throw Error('Review rewrote immutable report');if(errors.length||finalReads.length)throw Error(JSON.stringify({errors,finalReads}));
  fs.writeFileSync(path.join(out,'cont43-report-lifecycle-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['independent-worker-fixture','ordinary-fee-benchmark-policy','position-and-exit-tables','monthly-append-only-review','stale-head409-and-explicit-recheck','viewer-denied','refresh-history-immutable-report','bundle-export'],plan_id:plan.id,report,review_history:final,page_errors:errors,final_reads:finalReads},null,2));console.log('PASS CONT43 report lifecycle: eight actual flows');
 }catch(e){await page.screenshot({path:path.join(out,'cont43-report-lifecycle-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
