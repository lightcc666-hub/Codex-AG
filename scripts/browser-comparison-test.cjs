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

   if(kind==='portfolio-flows')content.flows=[{flow_id:'synthetic-in',business_time:dates[71]+'T23:59:00+08:00',available_at:dates[60]+'T09:00:00+08:00',amount_cny:'1000.00',source:'SELF-AUTHORED SIMULATION ONLY'},{flow_id:'synthetic-out',business_time:dates[72]+'T23:59:00+08:00',available_at:dates[60]+'T09:00:00+08:00',amount_cny:'-500.00',source:'SELF-AUTHORED SIMULATION ONLY'}];
   await input.fill(JSON.stringify(content));
   versions[kind]=await click(panel,'发布'+title,'/'+kind);
  }
  for(const [label,kind] of [['组合政策版本','portfolio-policies'],['撮合与费用规则版本','portfolio-rules'],['研究账户快照版本','research-account-snapshots']]){
   const select=page.getByLabel(new RegExp('^'+label)).filter({has:page.locator('option')});await expect(select.locator('option[value="'+versions[kind].id+'"]')).toBeAttached();await select.selectOption(versions[kind].id);
  }
  await page.getByLabel(/^公司行为覆盖版本选择/).selectOption(versions['portfolio-actions'].id);await page.getByLabel(/^模拟资金流评价版本选择/).selectOption(versions['portfolio-flows'].id);
  const target=await click(page,'计算并保存目标组合','/portfolios/targets');
  await page.getByRole('button',{name:'以当前目标预填比较草稿',exact:true}).click();
  await expect(page.getByLabel(/^比较使用的固定目标/)).toHaveValue(target.id);
  await page.getByLabel('比较研究名称',{exact:true}).fill('固定条件退出消融真实worker');await page.getByLabel(/^比较使用的固定目标/).selectOption(target.id);await page.getByLabel('比较结束日期',{exact:true}).fill(dates[73]);
  await page.getByLabel(/^方法实际已知时点/).fill(new Date().toISOString());await page.getByLabel('预登记比较假设',{exact:true}).fill('固定数据与成交成本，仅改变退出规则；不足样本保留INCONCLUSIVE。');
  await page.getByLabel(/^退出政策 JSON/).fill(JSON.stringify([{id:'synthetic-hold-two',version:1,kind:'MAX_HOLDING_SESSIONS',max_holding_sessions:2,drawdown_threshold:null},{id:'synthetic-dd-one-percent',version:1,kind:'UNIT_NAV_DRAWDOWN',max_holding_sessions:null,drawdown_threshold:'0.01'}]));
  await page.getByLabel(/^不确定性预登记 JSON/).fill(JSON.stringify({method:'PAIRED_CIRCULAR_MOVING_BLOCK',block_length:2,repetitions:50,seed:14,confidence:'0.95',minimum_sessions:20}));
  await page.getByLabel('登记固定统计协议 MetricsSpec',{exact:true}).check();
  await page.getByLabel('每年观测会话数',{exact:true}).fill('250');
  await page.getByLabel('描述性统计最低观测数',{exact:true}).fill('20');
  const comparison=await click(page,'登记不可变比较研究','/portfolio-comparisons');const job=await click(page,'运行固定比较','/portfolio-comparisons/'+comparison.id+'/runs');
  await expect.poll(async()=> (await get('/jobs/'+(job.job_id||job.id))).status,{timeout:60000}).toBe('SUCCEEDED');
  const first=await get('/portfolio-comparisons/'+comparison.id+'/report'),r=first.content;
  if(comparison.content.config.metrics.periods_per_year!==250||comparison.content.config.metrics.minimum_observations!==20)throw Error('Explicit registered protocol changed');
  if(Object.keys(r.comparison.metrics_by_arm||{}).length!==5)throw Error('Registered statistics dropped an arm');
  for(const stats of Object.values(r.comparison.metrics_by_arm)){if(stats.config.periods_per_year!==250||Object.values(stats.metrics).some(v=>v.value!==null||v.reason!=='INSUFFICIENT_SAMPLE'||v.sample_size<1))throw Error('Short-window statistics were fabricated');}
  if(r.arms.length!==5||r.comparison.decision!=='INCONCLUSIVE')throw Error('Missing complete five-arm research report');
  const roles=r.arms.map(a=>a.arm_id);for(const id of ['candidate_none','candidate_max_holding','candidate_drawdown','universe_equal_weight_none','cash'])if(!roles.includes(id))throw Error('Missing fixed arm '+id);
  if(r.arms.some(a=>a.status!=='COMPLETED'))throw Error('Fixture arm failed: '+JSON.stringify(r.arms.map(a=>({id:a.arm_id,status:a.status,error:a.error}))));
  const cash=r.arms.find(a=>a.arm_id==='cash');if(cash.report.fills.length||!cash.report.ledger.length||Number(cash.metrics.total_return)!==0)throw Error('Cash control not actual flow-neutral ledger');
  const hold=r.arms.find(a=>a.arm_id==='candidate_max_holding');if(!hold.report.fills.some(f=>f.side==='SELL'))throw Error('Holding exit did not execute actual sell');
  if(r.comparison.benchmark.status!=='MISSING')throw Error('Missing benchmark silently substituted');
  if(!r.comparison.uncertainty.length||r.comparison.uncertainty.some(v=>v.status!=='INSUFFICIENT_SAMPLE'||v.interval!==null))throw Error('Five-session fixture fabricated statistical certainty');
  fs.writeFileSync(path.join(out,'comparison-first-report.json'),JSON.stringify(first,null,2));
  await expect(page.getByText('同条件多臂实际报告',{exact:true})).toBeVisible({timeout:12000});
  await expect(page.getByRole('heading',{name:'预登记逐臂描述性统计',exact:true})).toBeVisible();
  const beforeRefresh=await get('/portfolio-comparisons/'+comparison.id);
  await page.reload();
  const login=page.getByPlaceholder('粘贴本地访问令牌');
  if(await login.isVisible()){await login.fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();}
  await page.getByRole('link',{name:'预测组合研究',exact:true}).click();
  await expect(page.getByText('同条件多臂实际报告',{exact:true})).toBeVisible({timeout:12000});
  const afterRefresh=await get('/portfolio-comparisons/'+comparison.id);
  if(!equal(beforeRefresh.attempts,afterRefresh.attempts))throw Error('Refresh created a new attempt');
  const secondJob=await click(page,'复现固定比较（新尝试）','/portfolio-comparisons/'+comparison.id+'/reproduce');await expect.poll(async()=> (await get('/jobs/'+(secondJob.job_id||secondJob.id))).status,{timeout:60000}).toBe('SUCCEEDED');
  const second=await get('/portfolio-comparisons/'+comparison.id+'/report'),detail=await get('/portfolio-comparisons/'+comparison.id);if((detail.attempts||[]).length<2)throw Error('Reproduction attempts disappeared');
  if(!equal(r.arms,second.content.arms)||!equal(r.comparison,second.content.comparison))throw Error('Fixed manifest reproduction changed financial/statistical values');
  if(Object.values(second.content.reproducibility.checks||{}).some(checks=>Object.values(checks).some(v=>v.status!=='MATCH')))throw Error('Registered reproduction component mismatch');
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'下载认证比较证据包',exact:true}).click();const exported=path.join(out,'comparison-bundle.json');await (await download).saveAs(exported);const bundle=JSON.parse(fs.readFileSync(exported));
  if(bundle.raw_data_exported!==false||!bundle.source_hashes||!bundle.manifest||!bundle.report)throw Error('Bundle provenance/raw export contract missing');
  if(!equal(bundle.report.content,second.content)||!equal(bundle.manifest.content,comparison.content)||bundle.attempts.length<2)throw Error('Authenticated bundle differs from frozen manifest/report/attempts');
  if(bundle.research_chain?.self_contained!==false||bundle.research_chain?.items.length<10)throw Error('Bounded research evidence index missing');
  await expect(page.getByRole('heading',{name:'研究链证据索引',exact:true})).toBeVisible();
  await post('/data/snapshots/'+dataset.id+'/withdraw',{reason:'比较覆盖验证：合成来源撤回待复评',expected_sha256:dataset.sha256});
  await expect(page.getByText('比较覆盖验证：合成来源撤回待复评',{exact:false}).first()).toBeVisible({timeout:12000});
  await expect(page.getByText('BLOCKED：依赖已撤回，禁止新比较运行或复现',{exact:false})).toBeVisible({timeout:12000});
  const after=await get('/portfolio-comparisons/'+comparison.id+'/report');
  if(after.reassessment?.new_runs_allowed!==false||!equal(after.content,second.content))throw Error('Withdrawal overlay missing or immutable comparison changed');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(out,'comparison-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['explicit-frozen-comparison-registration-ui','actual-five-arm-worker-and-cash-ledger-ui','actual-holding-exit-and-missing-benchmark-ui','fixed-manifest-new-attempt-reproduction-ui','authenticated-comparison-bundle-ui','explicit-target-prefill-and-statistics-registration','short-window-unknown-statistics-all-five-arms','refresh-restores-selection-without-new-attempt','component-reproduction-and-bounded-evidence-index','withdrawn-source-blocks-new-run-preserves-report'],comparison_id:comparison.id,first_report:first,reproduced_report:second,attempts:detail.attempts,withdrawal_report:after,page_errors:errors},null,2));console.log('PASS comparison: ten real browser flows');
 }catch(e){await page.screenshot({path:path.join(out,'comparison-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
