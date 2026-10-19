// Explicit synthetic inputs -> fixed predictions -> real worker cost ledger.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const headers={Authorization:'Bearer '+token};
 async function post(p,data){const r=await page.request.post(base+'/api/v1'+p,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});if(!r.ok())throw Error(p+' HTTP '+r.status()+' '+await r.text());return r.json();}
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(p+' HTTP '+r.status()+' '+await r.text());return r.json();}
 async function click(scope,label,suffix){const w=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await scope.getByRole('button',{name:label,exact:true}).click();const r=await w;if(!r.ok())throw Error(suffix+' HTTP '+r.status()+' '+await r.text());return r.json();}
 try{
  // Own fixture and independent 2016 interval: global date-overlap seals apply across datasets.
  // Never read the shared 2025 demo or the CONT51 2023 holdout.
  // 80 sessions keep the default 80% validation boundary before decision index 68.
  const symbols=['SH.600000','SH.600036','SZ.000001'],dates=[],rows=[];
  for(let day=new Date('2016-01-08T00:00:00Z');dates.length<80;day.setUTCDate(day.getUTCDate()+1)){
   if(day.getUTCDay()===0||day.getUTCDay()===6)continue;
   const date=day.toISOString().slice(0,10),i=dates.length;dates.push(date);
   for(const [j,symbol]of symbols.entries()){
    const close=15+j*6+i*(.021+j*.003)+Math.sin(i/(4+j))*.4,open=close-Math.sin(i)*.04;
    const high=Math.max(open,close)+.12,low=Math.min(open,close)-.12;
    rows.push({symbol,date,open:open.toFixed(2),high:high.toFixed(2),low:low.toFixed(2),close:close.toFixed(2),
     volume:i===69?0:i>68?100000:1200000+i*1000+j*500,available_at:date+'T15:05:00+08:00',
     trade_status:i===69?'SUSPENDED':'TRADING',limit_up_price:(high*1.2).toFixed(2),limit_down_price:(low*.8).toFixed(2),company_action:'NONE'});
   }
  }
  if(dates.length!==80||rows.length!==240||dates[73]>=dates.at(-1))throw Error('Incomplete owned CONT53 fixture');
  const calendar=[];
  for(let day=new Date(dates[0]+'T00:00:00Z');day<=new Date(dates.at(-1)+'T00:00:00Z');day.setUTCDate(day.getUTCDate()+1)){
   for(const exchange of ['SH','SZ'])calendar.push({exchange,date:day.toISOString().slice(0,10),is_open:day.getUTCDay()!==0&&day.getUTCDay()!==6,available_at:'2015-01-01T00:00:00Z',reason:'CONT53 self-authored weekday calendar; not exchange evidence'});
  }
  const reference={name:'CONT53独立合成主数据日历',source:'cont53-owned-synthetic-fixture',source_version:'cont53-v1',source_document:'fixture://cont53/owned-stress',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:dates[0],coverage_end:dates.at(-1),calendar,instruments:symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',effective_to:dates[69],available_at:'2000-01-01T00:00:00Z'},{status:'SUSPENDED',effective_from:dates[69],effective_to:dates[70],available_at:'2000-01-01T00:00:00Z'},{status:'TRADING',effective_from:dates[70],available_at:'2000-01-01T00:00:00Z'}]}))};
  const ref=await post('/data/reference-versions',reference);
  const dataset=await post('/datasets/import',{name:'CONT53独立合成容量与停牌',source:'cont53-owned-synthetic-fixture',license:'SELF-AUTHORED',synthetic:true,reference_version_id:ref.id,rows});
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'AI 研究',exact:true}).click();
  const editor=page.locator('section.panel').filter({has:page.getByRole('heading',{name:'受限价量因子与不可变 FeatureSet',exact:true})});
  await editor.getByLabel('受限价量表达式',{exact:true}).fill('lag(close, -1)');
  const invalidResponse=page.waitForResponse(r=>r.url().endsWith('/research/features/preview')&&r.request().method()==='POST');
  await editor.getByRole('button',{name:'预览受限因子',exact:true}).click();
  const invalid=await invalidResponse;if(invalid.ok())throw Error('Future expression was accepted');
  await expect(page.getByRole('alert')).toBeVisible();
  await editor.getByLabel('受限价量表达式',{exact:true}).fill('close / lag(close, 1) - 1');
  const preview=await click(editor,'预览受限因子','/research/features/preview');
  if(!preview.preview_sha256)throw Error('Missing preview identity');
  // A changed expression must invalidate publication before any write is possible.
  await editor.getByLabel('受限价量表达式',{exact:true}).fill('close / lag(close, 2) - 1');
  await expect(editor.getByRole('button',{name:'确认预览并发布因子',exact:true})).toHaveCount(0);
  await editor.getByLabel('受限价量表达式',{exact:true}).fill('close / lag(close, 1) - 1');
  await click(editor,'预览受限因子','/research/features/preview');
  const definition=await click(editor,'确认预览并发布因子','/research/features');
  await editor.getByRole('button',{name:'加入列序 历史价格动量',exact:true}).click();
  await click(editor,'预览有序 FeatureSet','/research/feature-sets/preview');
  const featureSet=await click(editor,'确认列序并发布 FeatureSet','/research/feature-sets');
  await expect(page.getByTestId('selected-feature-set')).toHaveText(featureSet.id);
  await page.getByLabel('模型训练快照',{exact:true}).selectOption(dataset.id);
  await page.getByLabel('模型研究名称',{exact:true}).fill('CONT53 FeatureSet真实worker训练');
  const model=await click(page,'创建本地训练实验','/model-experiments');
  if(model.config.feature_set_version_id!==featureSet.id)throw Error('MODEL lost FeatureSet identity');
  const modelRow=page.getByRole('row').filter({has:page.getByRole('button',{name:'CONT53 FeatureSet真实worker训练',exact:true})});
  await click(modelRow,'启动训练','/model-experiments/'+model.id+'/runs');
  await expect.poll(async()=> (await get('/model-experiments/'+model.id)).status,{timeout:40000}).toBe('COMPLETED');
  const trained=await get('/model-experiments/'+model.id);
  if(!trained.feature_set_snapshot?.schema_hash)throw Error('Missing frozen schema');
  await page.getByLabel('预测使用的数据快照').selectOption(dataset.id);
  await page.getByLabel('预测历史截止时点').fill(dates[68]+'T23:59:59+08:00');
  const batch=await click(page,'生成并保存预测血缘','/model-experiments/'+model.id+'/predict');
  await expect(page.getByLabel('选择具体预测行')).toBeVisible();
  fs.writeFileSync(path.join(out,'cont53-feature-model.json'),JSON.stringify({definition,featureSet,model:trained,batch},null,2),{flag:'wx'});
  await page.getByRole('link',{name:'统一复现',exact:true}).click();
  await page.getByLabel('复现实验家族',{exact:true}).selectOption('MODEL');await page.getByLabel('复现来源对象 ID',{exact:true}).fill(model.id);
  const modelResponse=page.waitForResponse(r=>r.url().includes('/reconstruction/MODEL/'+model.id+'/bundle?scope=DEVELOPMENT')),modelDownload=page.waitForEvent('download');
  await page.getByRole('button',{name:'下载固定开发期复现包',exact:true}).click();const modelExported=await modelResponse;if(!modelExported.ok())throw Error(await modelExported.text());const modelBundle=await modelExported.json(),modelFile=path.join(out,'cont53-model-bundle.json');await(await modelDownload).saveAs(modelFile);
  fs.writeFileSync(path.join(out,'cont53-model-anchor.json'),JSON.stringify({sha256:modelBundle.bundle_sha256,origin:'AUTHENTICATED_EXPORT_RESPONSE',id:model.id,family:'MODEL'}),{flag:'wx'});
  await page.getByLabel('待核查复现包文件',{exact:true}).setInputFiles(modelFile);await page.getByLabel('独立保存的可信 SHA256',{exact:true}).fill(modelBundle.bundle_sha256);
  const modelVerified=await click(page,'明确执行复现核查','/reconstruction/verify');if(modelVerified.status!=='EXACT'||modelVerified.live_authorized!==false)throw Error('MODEL offline reconstruction failed');
  await page.getByRole('link',{name:'预测组合研究',exact:true}).click();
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
  await page.getByLabel('比较研究名称',{exact:true}).fill('CONT53五臂压力普通用户旅程');await page.getByLabel(/^比较使用的固定目标/).selectOption(target.id);await page.getByLabel('比较结束日期',{exact:true}).fill(dates[73]);
  await page.getByLabel(/^方法实际已知时点/).fill(new Date().toISOString());await page.getByLabel('预登记比较假设',{exact:true}).fill('固定数据与成交成本，仅改变退出规则；不足样本保留INCONCLUSIVE。');
  await page.getByLabel('持有期退出会话阈值',{exact:true}).fill('2');
  await page.getByLabel('单位净值回撤退出阈值',{exact:true}).fill('0.01');
  for(const [label,value]of [['时间区块长度','2'],['区块重采样次数','50'],['重采样随机种子','14'],['统计最低会话数','20']])await page.getByLabel(label,{exact:true}).fill(value);
  await page.getByLabel('登记执行压力矩阵与数值阈值',{exact:true}).check();
  const fields={'费用倍数':'2','额外滑点（基点）':'10','额外执行延迟会话数':'1','成交参与率乘数':'0.5','缺失行情起始会话偏移':'1','缺失行情会话数':'1','集中度压力持仓数':'1','集中度压力单股权重上限':'1','连续跌停起始会话偏移':'1','连续跌停会话数':'2','连续跌停每日跌幅比例':'0.1','筛查最低独立观测会话数':'2','筛查最大回撤比例':'1','筛查最低成本后收益比例':'-1','筛查最低压力收益比例':'-1','筛查最低已执行压力场景数':'1','筛查最低可观察变化场景数':'0','筛查最高未完全成交订单比例':'1'};
  for(const [label,value]of Object.entries(fields))await page.getByLabel(label,{exact:true}).fill(value);
  // A rounded floating-point boundary must not submit an invalid decimal.
  let invalidSubmissionCount=0;
  const countInvalid=request=>{if(request.method()==='POST'&&request.url().endsWith('/api/v1/portfolio-comparisons'))invalidSubmissionCount++;};
  page.on('request',countInvalid);
  await page.getByLabel('筛查最大回撤比例',{exact:true}).fill('1.0000000000000000000001');
  await page.getByRole('button',{name:'登记不可变比较研究',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'筛查最大回撤比例：超出登记范围'})).toBeVisible();
  page.off('request',countInvalid);if(invalidSubmissionCount!==0)throw Error('Invalid boundary was submitted to API');
  await page.getByLabel('筛查最大回撤比例',{exact:true}).fill('1');
  const comparison=await click(page,'登记不可变比较研究','/portfolio-comparisons');
  fs.writeFileSync(path.join(out,'cont53-browser-registration.json'),JSON.stringify(comparison,null,2),{flag:'wx'});
  const job=await click(page,'运行固定比较','/portfolio-comparisons/'+comparison.id+'/runs');
  await expect.poll(async()=> (await get('/jobs/'+(job.job_id||job.id))).status,{timeout:120000}).toBe('SUCCEEDED');
  const report=await get('/portfolio-comparisons/'+comparison.id+'/report'),matrix=report.content.execution_stress;
  if(matrix.cases.length!==7||matrix.cases.some(c=>c.arms.length!==5)||matrix.research_decision!=='INCONCLUSIVE')throw Error('Incomplete matrix or upgraded research decision');
  const region=page.getByRole('region',{name:'五臂执行压力报告',exact:true});
  await expect(region).toContainText('CONSECUTIVE_LIMIT_DOWN');await expect(region).toContainText('NO_OBSERVABLE_EFFECT');await expect(region).toContainText('INCONCLUSIVE');
  const progress=await get('/portfolio-comparisons/'+comparison.id+'/execution-progress');
  if(!progress.sessions.length||progress.sessions.at(-1).snapshot.slots.length!==35)throw Error('Missing persisted progress');
  fs.writeFileSync(path.join(out,'cont53-browser-report.json'),JSON.stringify(report,null,2),{flag:'wx'});
  fs.writeFileSync(path.join(out,'cont53-browser-progress.json'),JSON.stringify(progress,null,2),{flag:'wx'});
  await page.screenshot({path:path.join(out,'cont53-stress-matrix.png'),fullPage:true});
  await region.getByRole('link',{name:'统一复现：导出完整离线包并核验五臂压力结果'}).click();
  await page.getByLabel('复现实验家族',{exact:true}).selectOption('COMPARISON');await page.getByLabel('复现来源对象 ID',{exact:true}).fill(comparison.id);
  const response=page.waitForResponse(r=>r.url().includes('/reconstruction/COMPARISON/'+comparison.id+'/bundle?scope=DEVELOPMENT')),download=page.waitForEvent('download');
  await page.getByRole('button',{name:'下载固定开发期复现包',exact:true}).click();const exported=await response;if(!exported.ok())throw Error(await exported.text());const bundle=await exported.json(),file=path.join(out,'cont53-comparison-bundle.json');await(await download).saveAs(file);
  fs.writeFileSync(path.join(out,'cont53-comparison-anchor.json'),JSON.stringify({sha256:bundle.bundle_sha256,origin:'AUTHENTICATED_EXPORT_RESPONSE',id:comparison.id,family:'COMPARISON'}),{flag:'wx'});
  await page.getByLabel('待核查复现包文件',{exact:true}).setInputFiles(file);await page.getByLabel('独立保存的可信 SHA256',{exact:true}).fill(bundle.bundle_sha256);
  const verified=await click(page,'明确执行复现核查','/reconstruction/verify');if(verified.status!=='EXACT'||verified.live_authorized!==false)throw Error('Offline reconstruction failed');
  await page.getByLabel('独立保存的可信 SHA256',{exact:true}).fill('0'.repeat(64));const rejected=await click(page,'明确执行复现核查','/reconstruction/verify');if(rejected.status!=='REJECTED')throw Error('Wrong independent anchor accepted');
  if(errors.length)throw Error(JSON.stringify(errors));
  fs.writeFileSync(path.join(out,'cont53-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,id:comparison.id,feature_set_version_id:featureSet.id,model_id:model.id,bundle_sha256:bundle.bundle_sha256,comparison_id:comparison.id,synthetic:true,ordinary_stress_form:true,fixture:{source:'cont53-owned-synthetic-fixture',sessions:dates.length,rows:rows.length,dataset_id:dataset.id,reference_id:ref.id,start:dates[0],end:dates.at(-1),decision:dates[68],suspension:dates[69],comparison_end:dates[73]},results:[{family:'MODEL',id:model.id,file:'cont53-model-bundle.json',anchor:'cont53-model-anchor.json',verification:modelVerified,status:modelVerified.status},{family:'COMPARISON',id:comparison.id,file:'cont53-comparison-bundle.json',anchor:'cont53-comparison-anchor.json',verification:verified,status:verified.status}],matrix_dimensions:[7,5],verified,rejected,live_enabled:false,limits:['SYNTHETIC_ONLY','NO_REAL_FORWARD','BROWSER_NOT_PROCESS_RECOVERY']},null,2),{flag:'wx'});
 }catch(error){fs.writeFileSync(path.join(out,'cont53-browser-failure-'+Date.now()+'.json'),JSON.stringify({error:String(error),errors}),{flag:'wx'});await page.screenshot({path:path.join(out,'cont53-browser-failure-'+Date.now()+'.png'),fullPage:true}).catch(()=>{});throw error;}finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
