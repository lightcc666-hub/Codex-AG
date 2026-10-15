// Real UI registration and ledger-derived diagnostics; synthetic data, no mocked reports.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {isDeepStrictEqual:equal}=require('util');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))),token=tokens.owner;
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
  const reference={name:'压力浏览器独立合成主数据日历',source:'browser-library-governance-owned-synthetic-fixture',source_version:'cont22-library-v1',source_document:'fixture://browser-library-governance-reference',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:demo.start_date,coverage_end:demo.end_date,calendar,instruments:demo.symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))};
  const refRequest=await page.request.post(base+'/api/v1/data/reference-versions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:reference});
  if(refRequest.status()!==201)throw Error(await refRequest.text());const ref=await refRequest.json();
  const dataset=await post('/datasets/import',{name:'压力研究独立合成完整日历',source:'browser-library-governance-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  const end=d=>d+'T23:59:59.999999+08:00',span=(a,b)=>({start:dates[a],end:dates[b]});
  const body={name:'真实时间折叠浏览器验收',question:'仅用过去训练和验证信息是否产生可追溯的开发与最终诊断',hypothesis:'严格按预登记时间窗口，不通过最终测试挑选候选',model:{factors:['momentum','volatility'],lookback:3,horizon:1,candidate_alphas:[0.1,1]},plan:{id:'synthetic-stress-ui-folds',version:1,mode:'EXPANDING',refit_every_sessions:10,folds:[{fold_id:'fold-one',train:span(0,19),validation:span(22,29),test:span(32,39),refit_cutoff:end(dates[31])},{fold_id:'fold-two',train:span(0,29),validation:span(32,39),test:span(42,49),refit_cutoff:end(dates[41])}],final_holdout:span(60,69),evaluation_cutoff:end(dates[52]),final_evaluation_cutoff:end(dates[69]),embargo:{label_horizon_sessions:1,publish_delay_sessions:0}},uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:15,confidence:'0.95',minimum_sessions:20},method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',research_source:{kind:'USER_PROPOSAL',id:'synthetic-walkforward-ui',version:'1',known_at:new Date().toISOString()},max_seconds:30};
  const sample=JSON.parse(fs.readFileSync(path.join(__dirname,'../docs/continuation/cont11/engine/synthetic-example.json')));
  const policy=await post('/portfolio-policies',{...sample.policy,id:'cont22-library-synthetic-policy',allowed_symbols:dataset.symbols,top_n:2,cash_buffer:'0.10',max_weight:'0.60',max_participation:'0.10',slippage_bps:'2',valid_until:end(dates[79]),data_cutoff_time:'23:59'});
  const rules=await post('/portfolio-rules',{...sample.rules,id:'cont22-library-synthetic-fees',rules:[{...sample.rules.rules[0],symbols:dataset.symbols,effective_from:dates[0],effective_to:dates[79],available_at:'2024-01-01T00:00:00+08:00'}]});
  const account=await post('/research-account-snapshots',{...sample.account,id:'cont22-library-development-account',as_of:end(dates[32]),cash_cny:'100000.00'});
  const finalAccount=await post('/research-account-snapshots',{...sample.account,id:'cont22-library-final-account',as_of:end(dates[60]),cash_cny:'120000.00'});
  const actions=await post('/portfolio-actions',{id:'cont22-library-synthetic-empty-actions',version:1,source_version:'self-authored-cont22-library',synthetic:true,available_at:'2024-01-01T00:00:00+08:00',coverage:dataset.symbols.map(symbol=>({symbol,coverage_start:dates[0],coverage_end:dates[79],status:'COMPLETE'})),actions:[]});
  const flows=await post('/portfolio-flows',{id:'cont22-library-synthetic-empty-flows',version:1,synthetic:true,coverage_start:dates[0],coverage_end:dates[79],completeness:'COMPLETE',valuation_policy:'EXACT_SESSION_CLOSE',flows:[]});
  const exit={id:'cont22-library-explicit-no-exit',version:1,kind:'NONE',max_holding_sessions:null,drawdown_threshold:null,signal_time:'SESSION_END_AFTER_FLOWS',execution:'NEXT_DECLARED_SESSION_DAILY_CLOSE',reentry:'FORBIDDEN'},schedule={id:'cont22-library-schedule',version:1,rebalance_every_forecast_sessions:2,gap_policy:'KEEP_PENDING',cross_fold_policy:'CARRY',receivable_policy:'BLOCK_WHILE_RECEIVABLES',stale_policy:'BLOCK_REBALANCE',partial_universe_policy:'BLOCK_DAY',order_replace_policy:'KEEP_IDENTICAL_CANCEL_CHANGED'};
  const training=await post('/datasets/import',{name:'影子独立早期合成训练集',source:'browser-library-governance-training-only',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows:rows.filter(r=>r.date<=dates[29])});
  const model=await post('/model-experiments',{name:'影子冻结模型合成训练',dataset_id:training.id,factors:['momentum'],lookback:2,horizon:1,candidate_alphas:[0.1,1]});
  await post('/model-experiments/'+model.id+'/runs',{});
  await expect.poll(async()=> (await get('/model-experiments/'+model.id)).status,{timeout:60000}).toBe('COMPLETED');
  const batch=await post('/model-experiments/'+model.id+'/predict',{dataset_id:dataset.id,as_of:end(dates[68])});
  const portfolioAccount=await post('/research-account-snapshots',{...sample.account,id:'cont22-comparison-account',as_of:batch.decision_time,cash_cny:'100000.00'});
  const target=await post('/portfolios/targets',{prediction_batch_id:batch.batch_id,policy_id:policy.id,account_snapshot_id:portfolioAccount.id,rules_id:rules.id,action_version_id:actions.id,flow_version_id:flows.id});
  const comparison=await post('/portfolio-comparisons',{name:'资料接入绑定真实合成比较',hypothesis:'仅核验治理引用链，不证明论文因果或盈利',target_id:target.id,end_date:dates[73],primary_metric:'TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT',method_known_at:new Date().toISOString(),historical_claim:'POST_HOC_TRANSFER',exit_policies:[{id:'cont22-hold',version:1,kind:'MAX_HOLDING_SESSIONS',max_holding_sessions:2},{id:'cont22-dd',version:1,kind:'UNIT_NAV_DRAWDOWN',drawdown_threshold:'0.01'}],uncertainty:{method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:22,confidence:'0.95',minimum_sessions:20},max_seconds:30});
  const job=await post('/portfolio-comparisons/'+comparison.id+'/runs',{});await finished(job);
  const item=await post('/research-items/imports',{title:'CONT22自著合成治理验证资料',kind:'method',source_url:'https://example.com/cont22/self-authored-governance',external_id:'cont22-self-authored-governance',abstract:'自著合成测试，仅验证资料引用和本地工程链。',license:'SELF-AUTHORED'});
  const source=await post('/research-items/'+item.id+'/versions',{version:'v1',content:'自著合成方法：固定预测排序后按登记政策配置组合。此例不主张实盘盈利，不是外部论文复现。',license:'SELF-AUTHORED'});
  const evidence=await post('/research-items/'+item.id+'/evidence',{version_id:source.id,anchor:source.segments[0].anchor,quote:source.segments[0].original,claim:'合成夹具用于验证版本绑定；效果仍未知。',claim_type:'LIMITATION'});
  const runtimeBefore=await get('/runtime-controls');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.researcher);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.goto(base+'/#library?id='+item.id);
  const dimensions=[['relevance','项目相关性'],['method','方法与实验可信度'],['data','数据与A股适用性'],['reproducibility','可复现性'],['complementarity','与现有基线互补性'],['integration','集成与维护成本'],['risk','风险与可解释性']];
  await page.getByLabel('项目相关性评分',{exact:true}).selectOption('0');await page.getByLabel('方法与实验可信度评分',{exact:true}).selectOption('4');
  for(const [key,label] of dimensions)await page.getByLabel(label+(key==='relevance'||key==='method'?'评分证据说明':'缺失原因'),{exact:true}).fill(key==='relevance'?'已明确：本例没有独立策略改进贡献':key==='method'?'已核验固定比较账本及实际执行记录':'尚未核验 '+key+' 的外部证据');
  await page.getByLabel(/^评分引用证据 ID/).fill(evidence.id);await page.getByLabel('七维评分备注',{exact:true}).fill('零与未知分别保存，不以乐观上界晋级');
  const review=await click('保存七维评分与未知原因','/research-items/'+item.id+'/reviews');
  if(review.scoring.scores.relevance!==0||review.scoring.scores.risk!==null||review.scoring.p_min!==16||review.scoring.p_max!==76||review.scoring.coverage!==0.4)throw Error('Unknown/zero or weighted interval changed');
  await expect(page.getByRole('region',{name:'七维评分记录 '+review.id,exact:true})).toContainText('尚未核验 risk 的外部证据');
  await page.getByLabel('接入卡原文版本',{exact:true}).selectOption(source.id);await page.getByLabel('技术接入目标模块',{exact:true}).selectOption('PORTFOLIO');await page.getByLabel('接入卡实际实现版本',{exact:true}).selectOption(policy.id);
  const texts={'输入数据':'合成日线与固定预测批次 '+batch.batch_id,'数据可用时点与约束':'仅使用冻结预测时点已知数据','输出类型':'登记组合目标权重','与现有方法的差异':'本例无新方法改进声明，只核验引用绑定','额外依赖':'沿用已锁定本地依赖，无外部执行','计算成本与预算':'实际本地有界比较，最大30秒；无付费服务','预期研究或工程效果':'验证可追溯接入说明，不预期或保证盈利','失败条件':'引用不一致、来源不可读、账本不一致即拒绝','明确回退目标':'保持既有固定组合政策 '+policy.id,'原文方法与公式条件':source.segments[0].original,'本系统适配假设':'合成日线、费用和容量是假设，不是市场事实'};
  for(const [label,value] of Object.entries(texts))await page.getByLabel('接入卡：'+label,{exact:true}).fill(value);
  await page.getByLabel(/^接入卡原文证据 ID/).fill(evidence.id);const card=await click('发布版本化技术接入卡','/research-items/'+item.id+'/integration-cards');
  if(card.implementation_ref!==policy.id||card.source_version_sha256!==source.sha256)throw Error('Card lost version or implementation identity');
  await page.getByLabel('申请使用的接入卡',{exact:true}).selectOption(card.id);await page.getByLabel('采用申请实验比较',{exact:true}).selectOption(comparison.id);
  for(const [label,value] of [['比较绑定的策略版本',policy.content.strategy_version],['实际资源成本','本地比较已实际执行；费用无外部付费'],['兼容性','同一冻结政策与本地成本账本'],['采用风险','合成及事后研究，不是策略证明'],['采用回退目标',policy.id]])await page.getByLabel(label,{exact:true}).fill(value);
  await page.getByLabel('申请证据等级',{exact:true}).selectOption('E0');await page.getByLabel('申请结果状态',{exact:true}).selectOption('RESEARCH_ONLY');
  const requested=await click('提交技术采用申请','/research-items/'+item.id+'/adoptions');if(requested.status!=='REQUESTED'||requested.live_permission!==false)throw Error('Research proposal autoapproved or enabled live');
  await page.reload();await expect(page.getByRole('cell',{name:'REQUESTED',exact:true})).toBeVisible();
  const detail=await get('/research-items/'+item.id);if(detail.reviews.find(r=>r.id===review.id).scoring.scores.risk!==null)throw Error('Reload rewrote unknown score');
  await page.getByRole('button',{name:requested.id,exact:true}).click();await page.getByLabel('所有者独立决定理由',{exact:true}).fill('研究角色不能自批');
  const deniedWait=page.waitForResponse(r=>r.url().endsWith('/research-adoptions/'+requested.id+'/decisions')&&r.request().method()==='POST');await page.getByRole('button',{name:'所有者批准研究申请',exact:true}).click();if((await deniedWait).status()!==403)throw Error('Researcher approved own request');
  await page.getByRole('button',{name:'退出登录',exact:true}).click();await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.goto(base+'/#library?id='+item.id);await page.getByRole('button',{name:requested.id,exact:true}).click();await page.getByLabel('所有者独立决定理由',{exact:true}).fill('仅批准绑定政策的有界研究使用；不认定独立自然人或策略有效');
  await click('所有者批准研究申请','/research-adoptions/'+requested.id+'/decisions');await page.reload();
  const approved=await get('/research-adoptions/'+requested.id);if(approved.effective_status!=='APPROVED_RESEARCH_ONLY'||approved.decisions.length!==1||approved.live_permission!==false||approved.shadow_permission!==false)throw Error('Approval lost scope/history');
  await expect(page.getByRole('cell',{name:'APPROVED_RESEARCH_ONLY',exact:true})).toBeVisible();
  // Shadow/live requests are real persisted blocked proposals, not disabled-looking mocks.
  const blocked=[];for(const scope of ['SHADOW','LIVE']){
   const current=await get('/research-items/'+item.id+'/adoptions');const body={...Object.fromEntries(['integration_card_id','comparison_id','strategy_version','evidence_level','result_status','resource_cost','compatibility','risks','rollback_target'].map(k=>[k,requested[k]])),requested_scope:scope,expected_version:current.version};
   const value=await post('/research-items/'+item.id+'/adoptions',body);if(value.status!=='BLOCKED'||value.live_permission!==false||value.shadow_permission!==false)throw Error('Forbidden scope was granted');blocked.push(value);
  }
  await page.reload();await expect(page.getByRole('cell',{name:'BLOCKED',exact:true})).toHaveCount(2);
  const runtimeAfter=await get('/runtime-controls');if(runtimeAfter.live_enabled!==false||runtimeAfter.stopped!==runtimeBefore.stopped)throw Error('Library governance altered trading control');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(out,'library-governance-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['seven-dimension-null-zero-interval-and-refresh-ui','complete-versioned-card-and-real-comparison-binding-ui','research-proposal-role-separated-decision-and-blocked-scope-history'],item_id:item.id,review,card,requested,approved,blocked,runtime_before:runtimeBefore,runtime_after:runtimeAfter,page_errors:errors},null,2));console.log('PASS library governance: three real flow groups');
 }catch(e){await page.screenshot({path:path.join(out,'library-governance-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
