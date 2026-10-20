// CONT54 self-authored 2015 fixture; no shared demo or final-period access.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {isDeepStrictEqual:equal}=require('util');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))),token=tokens.owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const headers={Authorization:'Bearer '+token};
 async function post(p,data){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(!r.ok())throw Error(p+' '+r.status()+' '+await r.text());return r.json();}
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(p+' '+await r.text());return r.json();}
 async function click(label,suffix){const w=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await page.getByRole('button',{name:label,exact:true}).click();const r=await w;if(!r.ok())throw Error(suffix+' '+r.status()+' '+await r.text());return r.json();}
 async function finished(job){await expect.poll(async()=> (await get('/jobs/'+(job.job_id||job.id))).status,{timeout:90000}).toBe('SUCCEEDED');}
 async function register(family,source_id){const body={family,source_id,component_scope:'DEVELOPMENT',parent_version_id:null},v=await post('/research-strategy-versions/preview',body);return post('/research-strategy-versions',{...body,expected_source_sha256:v.source_sha256});}
 async function baseline(){await page.getByRole('button',{name:'核对最新变更基线',exact:true}).click();await expect(page.getByRole('button',{name:'追加变更研究决定',exact:true})).toBeEnabled();}
 async function save(){await click('预览实际变更与依赖','/change-controls/preview');await page.getByLabel('确认变更预览与再验证要求',{exact:true}).check();return click('保存固定变更提案','/change-controls');}
 async function decide(id,action,reason){await page.getByLabel('变更研究决定',{exact:true}).selectOption(action);await page.getByLabel('变更决定理由',{exact:true}).fill(reason);await baseline();return click('追加变更研究决定','/change-controls/'+id+'/decisions');}
 try{
  const symbols=['SH.600000','SH.600036','SZ.000001'],dates=[],rows=[];
  for(let day=new Date('2015-01-08T00:00:00Z');dates.length<80;day.setUTCDate(day.getUTCDate()+1)){
   if(day.getUTCDay()===0||day.getUTCDay()===6)continue;
   const date=day.toISOString().slice(0,10),i=dates.length;dates.push(date);
   for(const [j,symbol]of symbols.entries()){
    const close=15+j*6+i*(.021+j*.003)+Math.sin(i/(4+j))*.4,open=close-Math.sin(i)*.04;
    const high=Math.max(open,close)+.12,low=Math.min(open,close)-.12;
    rows.push({symbol,date,open:open.toFixed(2),high:high.toFixed(2),low:low.toFixed(2),close:close.toFixed(2),
     volume:i===69?0:1200000+i*1000+j*500,available_at:date+'T15:05:00+08:00',
     trade_status:i===69?'SUSPENDED':'TRADING',limit_up_price:(high*1.2).toFixed(2),limit_down_price:(low*.8).toFixed(2),company_action:'NONE'});
   }
  }
  if(dates.length!==80||rows.length!==240||dates[73]>=dates.at(-1))throw Error('Incomplete owned CONT54 fixture');
  const calendar=[];
  for(let day=new Date(dates[0]+'T00:00:00Z');day<=new Date(dates.at(-1)+'T00:00:00Z');day.setUTCDate(day.getUTCDate()+1)){
   for(const exchange of ['SH','SZ'])calendar.push({exchange,date:day.toISOString().slice(0,10),is_open:day.getUTCDay()!==0&&day.getUTCDay()!==6,available_at:'2014-01-01T00:00:00Z',reason:'CONT54 self-authored weekday calendar; not exchange evidence'});
  }
  const reference={name:'CONT54独立合成主数据日历',source:'cont54-owned-synthetic-fixture',source_version:'cont54-v1',source_document:'fixture://cont54/owned-stress',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:dates[0],coverage_end:dates.at(-1),calendar,instruments:symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',effective_to:dates[69],available_at:'2000-01-01T00:00:00Z'},{status:'SUSPENDED',effective_from:dates[69],effective_to:dates[70],available_at:'2000-01-01T00:00:00Z'},{status:'TRADING',effective_from:dates[70],available_at:'2000-01-01T00:00:00Z'}]}))};
  const ref=await post('/data/reference-versions',reference);
  const dataset=await post('/datasets/import',{name:'CONT54独立合成容量与停牌',source:'cont54-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  const end=d=>d+'T23:59:59.999999+08:00',span=(a,b)=>({start:dates[a],end:dates[b]});
  const body={name:'CONT54自足报告开发期验收',question:'仅用过去训练和验证信息是否产生可追溯的开发与最终诊断',hypothesis:'严格按预登记时间窗口，不通过最终测试挑选候选',model:{factors:['momentum','volatility'],lookback:3,horizon:1,candidate_alphas:[0.1,1]},plan:{id:'synthetic-ui-folds',version:1,mode:'EXPANDING',refit_every_sessions:10,folds:[{fold_id:'fold-one',train:span(0,19),validation:span(22,29),test:span(32,39),refit_cutoff:end(dates[31])},{fold_id:'fold-two',train:span(0,29),validation:span(32,39),test:span(42,49),refit_cutoff:end(dates[41])}],final_holdout:span(60,69),evaluation_cutoff:end(dates[52]),final_evaluation_cutoff:end(dates[69]),embargo:{label_horizon_sessions:1,publish_delay_sessions:0}},uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:15,confidence:'0.95',minimum_sessions:20},method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',research_source:{kind:'USER_PROPOSAL',id:'synthetic-walkforward-ui',version:'1',known_at:new Date().toISOString()},max_seconds:30};
  const sample=JSON.parse(fs.readFileSync(path.join(__dirname,'../docs/continuation/cont11/engine/synthetic-example.json')));
  const policy=await post('/portfolio-policies',{...sample.policy,id:'cont54-synthetic-policy',allowed_symbols:dataset.symbols,top_n:2,cash_buffer:'0.10',max_weight:'0.60',max_participation:'0.10',slippage_bps:'2',valid_until:end(dates[79]),data_cutoff_time:'23:59'});
  const rules=await post('/portfolio-rules',{...sample.rules,id:'cont54-synthetic-fees',rules:[{...sample.rules.rules[0],symbols:dataset.symbols,effective_from:dates[0],effective_to:dates[79],available_at:'2014-01-01T00:00:00+08:00'}]});
  const account=await post('/research-account-snapshots',{...sample.account,id:'cont54-development-account',as_of:end(dates[32]),cash_cny:'100000.00'});
  const finalAccount=await post('/research-account-snapshots',{...sample.account,id:'cont54-final-account',as_of:end(dates[60]),cash_cny:'120000.00'});
  const actions=await post('/portfolio-actions',{id:'cont54-synthetic-empty-actions',version:1,source_version:'self-authored-cont54',synthetic:true,available_at:'2014-01-01T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:dates[0],coverage_end:dates[79],status:'COMPLETE'})),actions:[]});
  const flows=await post('/portfolio-flows',{id:'cont54-synthetic-empty-flows',version:1,synthetic:true,coverage_start:dates[0],coverage_end:dates[79],completeness:'COMPLETE',valuation_policy:'EXACT_SESSION_CLOSE',flows:[]});
  const exit={id:'cont54-explicit-no-exit',version:1,kind:'NONE',max_holding_sessions:null,drawdown_threshold:null,signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'},schedule={id:'cont54-schedule',version:1,rebalance_every_forecast_sessions:2,gap_policy:'KEEP_PENDING',cross_fold_policy:'CARRY',receivable_policy:'BLOCK_WHILE_RECEIVABLES',stale_policy:'BLOCK_REBALANCE',partial_universe_policy:'BLOCK_DAY',order_replace_policy:'KEEP_IDENTICAL_CANCEL_CHANGED'};
  const portfolio={policy_id:policy.id,rules_id:rules.id,development_account_id:account.id,final_account_id:finalAccount.id,action_version_id:actions.id,flow_version_id:flows.id,exit_policy:exit,schedule};
  const plan=await post('/walk-forward-plans',{...body,dataset_id:dataset.id,portfolio});
  await finished(await post('/walk-forward-plans/'+plan.id+'/development-runs',{}));
  const policyBody={enabled_periods:['DAILY','WEEKLY','MONTHLY'],timezone:'Asia/Shanghai',week_boundary:'MONDAY',month_boundary:'CALENDAR_MONTH',valuation_cutoff:'23:59:59',benchmark_id:null,fee_basis:'AFTER_COST',benchmark_mode:'EQUAL_WEIGHT',cost_policy:{method:'FIFO_CENTS_V1',initial_cost_basis:[]},cashflow_method:'SEGMENTED_TWR',delivery_scope:'IN_APP'};
  const reportPolicy=await post('/research-report-policies',policyBody);
  await post('/walk-forward-plans/'+plan.id+'/report-policy',{policy_id:reportPolicy.id,expected_head_sha256:null,reason:'CONT54 fixed synthetic report baseline'});
  const reportBody={plan_id:plan.id,arm:'candidate',period:'MONTHLY',period_date:dates[49]},rp=await post('/research-reports/preview',reportBody);
  const report=await post('/research-reports',{...reportBody,expected_preview_sha256:rp.preview_sha256}),registered=await register('PERIOD_REPORT',report.id);
  // Separately prepare two fixed five-arm comparison sources, changing only the exit threshold.
  // WF final holdout seals dates globally: use a second, disjoint 2015 Q3 window.
  const comparisonDates=[];for(let day=new Date('2015-07-06T00:00:00Z');comparisonDates.length<80;day.setUTCDate(day.getUTCDate()+1)){if(day.getUTCDay()!==0&&day.getUTCDay()!==6)comparisonDates.push(day.toISOString().slice(0,10));}
  const shiftedRows=rows.map(r=>{const d=comparisonDates[dates.indexOf(r.date)];return {...r,date:d,available_at:d+'T15:05:00+08:00',volume:1200000,trade_status:'TRADING'};});
  const comparisonCalendar=[];for(let day=new Date(comparisonDates[0]+'T00:00:00Z');day<=new Date(comparisonDates.at(-1)+'T00:00:00Z');day.setUTCDate(day.getUTCDate()+1)){for(const exchange of ['SH','SZ'])comparisonCalendar.push({exchange,date:day.toISOString().slice(0,10),is_open:day.getUTCDay()!==0&&day.getUTCDay()!==6,available_at:'2014-01-01T00:00:00Z',reason:'CONT54 independent Q3 synthetic calendar'});}
  const comparisonReference=await post('/data/reference-versions',{...reference,name:'CONT54 independent Q3 reference',source_version:'cont54-q3',coverage_start:comparisonDates[0],coverage_end:comparisonDates.at(-1),calendar:comparisonCalendar,instruments:reference.instruments.map(i=>({...i,status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))});
  const comparisonDataset=await post('/datasets/import',{name:'CONT54 independent Q3 comparison',source:'cont54-self-authored-q3',license:'SELF-AUTHORED',synthetic:true,reference_version_id:comparisonReference.id,rows:shiftedRows});
  const comparisonPolicy=await post('/portfolio-policies',{...sample.policy,id:'cont54-q3-policy',allowed_symbols:dataset.symbols,top_n:2,cash_buffer:'0.10',max_weight:'0.60',max_participation:'0.10',slippage_bps:'2',valid_until:end(comparisonDates[79]),data_cutoff_time:'23:59'});
  const comparisonRules=await post('/portfolio-rules',{...sample.rules,id:'cont54-q3-fees',rules:[{...sample.rules.rules[0],symbols:dataset.symbols,effective_from:comparisonDates[0],effective_to:comparisonDates[79],available_at:'2014-01-01T00:00:00+08:00'}]});
  const comparisonActions=await post('/portfolio-actions',{id:'cont54-q3-actions',version:1,source_version:'cont54-q3',synthetic:true,available_at:'2014-01-01T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:comparisonDates[0],coverage_end:comparisonDates[79],status:'COMPLETE'})),actions:[]});
  const comparisonFlows=await post('/portfolio-flows',{id:'cont54-q3-flows',version:1,synthetic:true,coverage_start:comparisonDates[0],coverage_end:comparisonDates[79],completeness:'COMPLETE',valuation_policy:'EXACT_SESSION_CLOSE',flows:[]});
  const model=await post('/model-experiments',{name:'CONT54 comparison model',dataset_id:comparisonDataset.id});await finished(await post('/model-experiments/'+model.id+'/runs',{}));
  const batch=await post('/model-experiments/'+model.id+'/predict',{dataset_id:comparisonDataset.id,as_of:end(comparisonDates[68])});
  const comparisonAccount=await post('/research-account-snapshots',{...sample.account,id:'cont54-comparison-account',as_of:end(comparisonDates[68]),cash_cny:'100000.00'});
  const target=await post('/portfolios/targets',{prediction_batch_id:batch.batch_id,policy_id:comparisonPolicy.id,rules_id:comparisonRules.id,account_snapshot_id:comparisonAccount.id,action_version_id:comparisonActions.id,flow_version_id:comparisonFlows.id});
  const commonExit={version:1,signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'};
  const comparisonBody={execution_stress:{schema_version:'comparison-execution-stress-v1',stress:{fee_multiplier:'2',slippage_add_bps:'10',execution_delay_sessions:1,participation_multiplier:'0.5',missing_session_offset:1,missing_session_count:1,concentration_top_n:1,concentration_max_weight:'1',limit_down_session_offset:1,limit_down_session_count:2,limit_down_daily_fraction:'0.1'},thresholds:{scope:'SOFTWARE_RESEARCH_SCREEN',min_observations:2,max_drawdown:'1',min_after_cost_return:'-1',min_stress_return:'-1',minimum_executed_stress_scenarios:1,minimum_observable_stress_scenarios:0,max_unfilled_order_fraction:'1'}},name:'CONT54 original exit',hypothesis:'Synthetic fixed five-arm change-control example',target_id:target.id,end_date:comparisonDates[75],primary_metric:'TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT',method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',exit_policies:[{...commonExit,id:'holding',kind:'MAX_HOLDING_SESSIONS',max_holding_sessions:2,drawdown_threshold:null},{...commonExit,id:'drawdown',kind:'UNIT_NAV_DRAWDOWN',max_holding_sessions:null,drawdown_threshold:'0.01'}],uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:14,confidence:'0.95',minimum_sessions:20}};
  const original=await post('/portfolio-comparisons',comparisonBody);await finished(await post('/portfolio-comparisons/'+original.id+'/runs',{}));
  const comparisonVersion=await register('COMPARISON',original.id);
  const candidate=await post('/portfolio-comparisons',{...comparisonBody,name:'CONT54 candidate exit',exit_policies:comparisonBody.exit_policies.map((p,i)=>i? p:{...p,max_holding_sessions:3})});
  await finished(await post('/portfolio-comparisons/'+candidate.id+'/runs',{}));
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'研究变更控制',exact:true}).click();
  await page.getByLabel('变更前已登记策略版本',{exact:true}).selectOption(registered.id);
  await page.getByLabel('修订后研究标题',{exact:true}).fill('CONT54明确文案修订');await page.getByLabel('变更提案理由',{exact:true}).fill('仅修订展示标题，保留固定报告与真实历史');
  const display=await save();await expect(page.getByRole('region',{name:'变更影响与再验证要求'})).toContainText('COSMETIC');
  const registeredEnvelope=await get('/change-controls/'+display.id+'/bundle');
  fs.writeFileSync(path.join(out,'cont54-display-registered-bundle.json'),JSON.stringify(registeredEnvelope),{flag:'wx'});
  fs.writeFileSync(path.join(out,'cont54-display-registered-anchor.json'),JSON.stringify({sha256:registeredEnvelope.expected_sha256,origin:'AUTHENTICATED_EXPORT_RESPONSE',id:display.id,family:'CHANGE_CONTROL'}),{flag:'wx'});
  await decide(display.id,'APPLY_DISPLAY','明确应用新标题，旧报告保留');
  // Simulate another authorized actor after this UI has explicitly pinned the head.
  await baseline();const beforeConcurrent=await get('/change-controls/'+display.id);
  await post('/change-controls/'+display.id+'/decisions',{expected_head_sha256:beforeConcurrent.head_sha256,action:'SUSPEND',reason:'并发暂停用于真实CAS测试'});
  const conflict=page.waitForResponse(r=>r.url().endsWith('/change-controls/'+display.id+'/decisions')&&r.request().method()==='POST');await page.getByRole('button',{name:'追加变更研究决定',exact:true}).click();if((await conflict).status()!==409)throw Error('Stale decision head accepted');await expect(page.getByRole('button',{name:'追加变更研究决定',exact:true})).toBeDisabled();
  await page.reload();await page.getByLabel('读取变更提案',{exact:true}).selectOption(display.id);await expect(page.getByText('并发暂停用于真实CAS测试',{exact:true})).toBeVisible();
  await page.getByLabel('变更前已登记策略版本',{exact:true}).selectOption(registered.id);await page.getByLabel('变更类型',{exact:true}).selectOption('CALCULATION');await page.getByLabel('变更提案理由',{exact:true}).fill('固定报告输入，明确比较税费前诊断和正式成本后口径');
  const calculation=await save();await baseline();await click('明确执行变更再验证','/change-controls/'+calculation.id+'/revalidate');await decide(calculation.id,'APPROVE_DEVELOPMENT','已核对真实重算证据，仅有限开发期使用');
  const calculated=await get('/change-controls/'+calculation.id),difference=calculated.evidence.at(-1).content.result.numeric_difference;
  if(difference.before.total_return===difference.after.total_return)throw Error('Fee-basis fixture has no actual numeric difference');
  await expect(page.getByRole('region',{name:'报告费用口径实际数值差异'})).toBeVisible();
  await page.getByLabel('变更前已登记策略版本',{exact:true}).selectOption(comparisonVersion.id);await page.getByLabel('变更类型',{exact:true}).selectOption('DECISION');await page.getByLabel('新候选家族',{exact:true}).selectOption('COMPARISON');await page.getByLabel('新候选来源对象 ID',{exact:true}).fill(candidate.id);await page.getByLabel('变更提案理由',{exact:true}).fill('持有会话阈值2改3，保留五臂全结果和旧观察');
  const decision=await save();await expect(page.getByRole('region',{name:'变更影响与再验证要求'})).toContainText('DECISION');await baseline();await click('明确执行变更再验证','/change-controls/'+decision.id+'/revalidate');const approved=await decide(decision.id,'APPROVE_DEVELOPMENT','核对固定候选已有真实五臂结果与离线重算');
  const childVersion=approved.event?.content?.data?.strategy_version_id;if(!childVersion)throw Error('Missing approved child strategy version');
  const evaluationBody={family:'COMPARISON',source_id:candidate.id,scope:'DEVELOPMENT',strategy_version_id:childVersion,evaluation_cutoff:end(comparisonDates[75])};
  const evaluationPreview=await post('/research-evaluations/preview',evaluationBody);
  await decide(decision.id,'SUSPEND','显式撤销有限研究使用，不删除历史');
  const suspendedResponse=await page.request.post(base+'/api/v1/research-evaluations/preview',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:evaluationBody});
  const suspendedEvaluation={status:suspendedResponse.status(),response:await suspendedResponse.json()};if(suspendedEvaluation.status!==409)throw Error('Suspended change scope still consumed by evaluation');
  const viewer=await page.request.post(base+'/api/v1/change-controls/'+decision.id+'/decisions',{headers:{Authorization:'Bearer '+tokens.viewer,'Idempotency-Key':crypto.randomUUID()},data:{expected_head_sha256:(await get('/change-controls/'+decision.id)).head_sha256,action:'APPROVE_DEVELOPMENT',reason:'viewer必须拒绝'}});if(viewer.status()!==403)throw Error('Viewer decision allowed');
  const results=[];
  for(const [name,item,classification]of [['display',display,'COSMETIC'],['calculation',calculation,'CALCULATION'],['decision',decision,'DECISION']]){
    await page.getByLabel('读取变更提案',{exact:true}).selectOption(item.id);
    await expect(page.getByRole('button',{name:'导出固定变更复核包',exact:true})).toBeVisible();
    const exportResponse=page.waitForResponse(r=>r.url().endsWith('/change-controls/'+item.id+'/bundle')),dl=page.waitForEvent('download');await page.getByRole('button',{name:'导出固定变更复核包',exact:true}).click();const response=await exportResponse;if(!response.ok())throw Error(await response.text());const envelope=await response.json();
    const prefix=name==='decision'?'cont54-changecontrol':'cont54-'+name,filename=prefix+'-bundle.json',anchorname=prefix+'-anchor.json',file=path.join(out,filename);await(await dl).saveAs(file);
    fs.writeFileSync(path.join(out,anchorname),JSON.stringify({sha256:envelope.expected_sha256,origin:'AUTHENTICATED_EXPORT_RESPONSE',id:item.id,family:'CHANGE_CONTROL'}),{flag:'wx'});
    await page.getByLabel('变更复核包文件',{exact:true}).setInputFiles(file);await page.getByLabel('独立保存的变更 SHA256',{exact:true}).fill(envelope.expected_sha256);const verification=await click('执行离线变更复核','/change-controls/verify');if(verification.status!=='VERIFIED')throw Error('Change offline verification failed: '+JSON.stringify(verification));
    results.push({name,classification,family:'CHANGE_CONTROL',id:item.id,file:filename,anchor:anchorname,verification,status:verification.status});
  }
  await page.getByLabel('独立保存的变更 SHA256',{exact:true}).fill('0'.repeat(64));const rejected=await click('执行离线变更复核','/change-controls/verify');if(rejected.status!=='REJECTED')throw Error('Wrong change-control anchor accepted');
  const verification=results.at(-1).verification;
  // Withdraw only a dedicated new snapshot through its normal API; ABC sources stay active.
  const withdrawalRows=shiftedRows.map(row=>({...row,...Object.fromEntries(['open','high','low','close','limit_up_price','limit_down_price'].map(k=>[k,(Number(row[k])+1).toFixed(2)]))}));
  const withdrawalDataset=await post('/datasets/import',{name:'CONT54 dedicated withdrawal control',source:'cont54-withdrawal-only',license:'SELF-AUTHORED',synthetic:true,reference_version_id:comparisonReference.id,rows:withdrawalRows});
  if([dataset.id,comparisonDataset.id].includes(withdrawalDataset.id))throw Error('Withdrawal control must have its own identity');
  const cash=await post('/experiments',{name:'CONT54 dependency withdrawal control',dataset_id:withdrawalDataset.id,strategy:'cash'});
  await finished(await post('/experiments/'+cash.id+'/runs',{}));const cashVersion=await register('RULE_BASELINE',cash.id);
  const withdrawal=await post('/data/snapshots/'+withdrawalDataset.id+'/withdraw',{expected_sha256:withdrawalDataset.sha256,reason:'CONT54 dedicated source eligibility test; retain original bytes'});
  await page.reload();await page.getByLabel('变更前已登记策略版本',{exact:true}).selectOption(cashVersion.id);
  await page.getByLabel('修订后研究标题',{exact:true}).fill('撤回依赖不得获得当前资格');await page.getByLabel('变更提案理由',{exact:true}).fill('独立快照通过正式API撤回后验证当前依赖阻断');
  const withdrawn=await save(),withdrawnDetail=await get('/change-controls/'+withdrawn.id),withdrawnPreview=withdrawnDetail.request.content.preview;
  if(!withdrawnPreview.classification.categories.includes('COSMETIC')||withdrawnPreview.plan.status!=='BLOCKED'||!withdrawnPreview.impact.blockers.includes('INCOMPLETE_COVERAGE'))throw Error('Withdrawn source eligibility was not conservatively blocked');
  await expect(page.getByRole('region',{name:'变更影响与再验证要求'})).toContainText('INCOMPLETE_COVERAGE');
  await expect(page.getByRole('button',{name:'明确执行变更再验证',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'核对最新变更基线',exact:true}).click();await expect(page.getByRole('button',{name:'追加变更研究决定',exact:true})).toBeDisabled();
  const withdrawnResponse=await page.request.post(base+'/api/v1/change-controls/'+withdrawn.id+'/decisions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:{expected_head_sha256:withdrawnDetail.head_sha256,action:'APPLY_DISPLAY',reason:'撤回依赖不得获得批准'}});
  const withdrawnRejected={status:withdrawnResponse.status(),response:await withdrawnResponse.json()};if(withdrawnRejected.status!==409)throw Error('Withdrawn dependency allowed');
  if(!equal((await get('/research-reports/'+report.id)).content,report.content))throw Error('Old report mutated');if(errors.length)throw Error(JSON.stringify(errors));
  await page.screenshot({path:path.join(out,'cont54-change-control.png'),fullPage:true});
  fs.writeFileSync(path.join(out,'cont54-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,live_enabled:false,id:decision.id,display_id:display.id,calculation_id:calculation.id,calculated,verification,rejected,consumer_scope:{child_strategy_version_id:childVersion,request:evaluationBody,approved_preview:evaluationPreview,suspended:suspendedEvaluation},withdrawn_dependency:{id:withdrawn.id,dataset_id:withdrawalDataset.id,withdrawal,preview:withdrawnPreview,rejected:withdrawnRejected},registered_negative_control:{file:'cont54-display-registered-bundle.json',anchor:'cont54-display-registered-anchor.json',id:display.id},fixture:{dataset_id:dataset.id,start:dates[0],end:dates.at(-1),sessions:dates.length,comparison_start:comparisonDates[0],comparison_end:comparisonDates.at(-1)},results,page_errors:errors},null,2),{flag:'wx'});
 }catch(e){fs.writeFileSync(path.join(out,'cont54-failure-'+Date.now()+'.json'),JSON.stringify({error:String(e),page_errors:errors}),{flag:'wx'});await page.screenshot({path:path.join(out,'cont54-failure-'+Date.now()+'.png'),fullPage:true}).catch(()=>{});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
