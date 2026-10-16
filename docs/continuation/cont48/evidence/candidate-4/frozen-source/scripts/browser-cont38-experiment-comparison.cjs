// Self-contained synthetic daily experiments through actual API, worker and UI.
const fs=require('fs'),path=require('path'),crypto=require('crypto'),assert=require('assert/strict');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
const canonical=v=>JSON.stringify(v,(_,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x);
const sha=v=>crypto.createHash('sha256').update(canonical(v)).digest('hex');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))),headers={Authorization:'Bearer '+tokens.owner};
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),errors=[],flows=[],evidence={};
 page.on('pageerror',e=>errors.push(e.message));
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(p+' '+r.status()+' '+await r.text());return r.json();}
 async function post(p,data={},status=201,token=tokens.owner){const r=await page.request.post(base+'/api/v1'+p,{headers:{Authorization:'Bearer '+token,'Idempotency-Key':crypto.randomUUID()},data});if(r.status()!==status)throw Error(p+' '+r.status()+' '+await r.text());return r.json();}
 async function complete(exp,status='SUCCEEDED'){const job=await post('/experiments/'+exp.id+'/runs',{},202);await expect.poll(async()=>(await get('/jobs/'+job.id)).status,{timeout:60000}).toBe(status);return get('/jobs/'+job.id);}
 async function originalFacts(exps){return Promise.all(exps.map(async e=>{const x=await get('/experiments/'+e.id);return {id:x.id,status:x.status,config:x.config,manifest:x.manifest,manifest_hash:x.manifest_hash};}));}
 async function select(exps){await page.goto(base+'/#experiments');for(const e of exps)await page.getByLabel('选择对比 '+e.name,{exact:true}).check();await page.getByRole('button',{name:'对比所选（'+exps.length+'）',exact:true}).click();}
 const panel=()=>page.locator('section.panel').filter({has:page.getByRole('heading',{name:'实验结果对比',exact:true})});
 const previewSection=()=>page.getByRole('region',{name:'成对重评有效参数预览',exact:true});
 async function preview(a,b){await page.getByLabel('重评基线实验',{exact:true}).selectOption(a.id);await page.getByLabel('重评候选实验',{exact:true}).selectOption(b.id);const result=page.waitForResponse(r=>r.url().includes('/experiments/reevaluation-preview?')&&r.request().method()==='GET');await page.getByRole('button',{name:'预览成对统一口径重评',exact:true}).click();const r=await result;expect(r.status()).toBe(200);await expect(previewSection()).toBeVisible();return r.json();}
 try{
  const controls=await get('/runtime-controls'),tag='CONT38 '+crypto.randomUUID().slice(0,8),dates=[];
  const calendar=[];for(let n=7;n<=18;n++){const date='2025-04-'+String(n).padStart(2,'0'),is_open=![12,13].includes(n);if(is_open)dates.push(date);for(const exchange of ['SH','SZ'])calendar.push({exchange,date,is_open,available_at:'2025-01-01T00:00:00Z',reason:'SELF_AUTHORED_SYNTHETIC_CONT38'});}
  const reference=await post('/data/reference-versions',{name:tag+' 合成参考',source:'cont38-self-authored',source_version:'v1',source_document:'fixture://cont38-comparison',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:dates[0],coverage_end:dates.at(-1),calendar,instruments:[{instrument_id:'ins_SH_600000',exchange:'SH',local_code:'600000',listed_at:'2000-01-01',name_history:[{name:'合成证券',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}]});
  const rows=dates.map(date=>({symbol:'SH.600000',date,open:'10.00',high:'10.00',low:'10.00',close:'10.00',volume:1000000,available_at:date+'T16:00:00+08:00'}));
  const dataset=await post('/datasets/import',{name:tag+' 平价合成日线',source:'cont38-self-authored',license:'SELF-AUTHORED',synthetic:true,reference_version_id:reference.id,rows});
  const make=(name,overrides={})=>post('/experiments',{name:tag+' '+name,dataset_id:dataset.id,strategy:'cash',initial_cash:'10000.00',lookback:1,top_n:1,holding_days:2,commission_rate:'0.001',...overrides});
  const baseline=await make('旧基线'),candidate=await make('旧候选',{strategy:'equal_weight',commission_rate:'0.003'}),draft=await make('未运行草稿');
  const baselineJob=await complete(baseline),candidateJob=await complete(candidate);
  const originalReports=await Promise.all([baseline,candidate].map(e=>get('/experiments/'+e.id+'/report')));
  expect(originalReports.every(r=>r.status==='COMPLETED'&&r.synthetic===true)).toBe(true);expect(Number(originalReports[1].metrics.total_return)).toBeLessThan(0);
  flows.push('actual-worker-completed-synthetic-baseline-and-negative-cost-candidate');
  const failedData=await post('/datasets/import',{name:tag+' 不支持拆股的合法失败输入',source:'cont38-self-authored',license:'SELF-AUTHORED',synthetic:true,reference_version_id:reference.id,rows:rows.map((r,i)=>({...r,company_action:i===0?'SPLIT':'NONE'}))});
  const failed=await make('真实失败保留',{dataset_id:failedData.id}),failedJob=await complete(failed,'FAILED');expect(failedJob.error).toContain('COMPANY_ACTION_UNSUPPORTED');
  const originalHash=sha(await originalFacts([baseline,candidate,draft,failed])),reportHashes=originalReports.map(sha);
  const compare=await get('/experiments/compare?ids='+[baseline.id,candidate.id].join(','));expect(compare.comparable).toBe(false);expect(compare.differences).toContain('commission_rate');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await select([baseline,candidate,failed]);await expect(panel().getByText('控制条件不同或存在 UNKNOWN，不能直接比较并归因于策略改进。',{exact:false})).toBeVisible();
  const failedRow=panel().locator('table').first().getByRole('row').filter({hasText:failed.id});await expect(failedRow).toHaveCount(1);await expect(failedRow.getByText('NOT_AVAILABLE',{exact:true})).toBeVisible();await expect(failedRow.getByText('UNKNOWN（无有效报告）',{exact:true})).toHaveCount(3);
  const failureComparison=await get('/experiments/compare?ids='+[baseline.id,candidate.id,failed.id].join(','));expect(failureComparison.items.find(e=>e.id===failed.id).status).toBe('FAILED');
  flows.push('different-fees-not-comparable-and-real-failed-column-retained');
  await page.getByLabel('选择对比 '+failed.name,{exact:true}).uncheck();await page.getByLabel('选择对比 '+draft.name,{exact:true}).check();await page.getByRole('button',{name:'对比所选（3）',exact:true}).click();
  const draftRow=panel().locator('table').first().getByRole('row').filter({hasText:draft.id});await expect(draftRow.getByText('NOT_AVAILABLE',{exact:true})).toBeVisible();await expect(draftRow.getByText('UNKNOWN（无有效报告）',{exact:true})).toHaveCount(3);
  flows.push('draft-column-retained-without-invented-metrics');
  let p=await preview(baseline,candidate);const configs=previewSection().locator('pre');assert.deepStrictEqual(JSON.parse(await configs.nth(0).textContent()),p.baseline.effective_config);assert.deepStrictEqual(JSON.parse(await configs.nth(1).textContent()),p.candidate.effective_config);
  expect(p.candidate.changes.some(c=>c.field==='commission_rate')).toBe(true);expect(p.candidate.effective_config.strategy).toBe('equal_weight');expect(p.baseline.effective_config.strategy).toBe('cash');
  await expect(previewSection().getByRole('button',{name:'确认创建成对重评草稿',exact:true})).toBeDisabled();flows.push('complete-effective-config-preview-with-explicit-unchecked-confirmation');
  await page.getByLabel('重评候选实验',{exact:true}).selectOption(draft.id);await expect(previewSection()).toHaveCount(0);await preview(baseline,candidate);await page.reload();await expect(previewSection()).toHaveCount(0);await expect(panel()).toHaveCount(0);
  flows.push('changing-pair-or-reloading-discards-preview-and-confirmation');
  await select([baseline,candidate]);p=await preview(baseline,candidate);
  const body={baseline_id:baseline.id,candidate_id:candidate.id,baseline_manifest_hash:p.baseline_manifest_hash,candidate_manifest_hash:p.candidate_manifest_hash,preview_hash:p.preview_hash};
  const jobsBefore=(await get('/jobs?summary=true')).items.map(j=>j.id).sort();
  await post('/experiments/reevaluations',body,403,tokens.viewer);expect((await get('/jobs?summary=true')).items.map(j=>j.id).sort()).toEqual(jobsBefore);flows.push('viewer-cannot-create-paired-reevaluation');
  await previewSection().getByLabel('我已核对有效参数，只创建两个新草稿，不启动回测或修改原实验',{exact:true}).check();
  const createdResponse=page.waitForResponse(r=>r.url().endsWith('/experiments/reevaluations')&&r.request().method()==='POST');await previewSection().getByRole('button',{name:'确认创建成对重评草稿',exact:true}).click();const createdHttp=await createdResponse;expect(createdHttp.status()).toBe(201);const pair=await createdHttp.json();
  await expect(panel().getByText('两个新 DRAFT 已创建，尚未启动。',{exact:true})).toBeVisible();
  expect(pair.baseline.status).toBe('DRAFT');expect(pair.candidate.status).toBe('DRAFT');expect((await get('/jobs?summary=true')).items.map(j=>j.id).sort()).toEqual(jobsBefore);expect(sha(await originalFacts([baseline,candidate,draft,failed]))).toBe(originalHash);
  const pendingComparison=await get('/experiments/compare?ids='+pair.baseline.id+','+pair.candidate.id);expect(pendingComparison.comparable).toBe(false);expect(pendingComparison.items.every(e=>e.metrics===null&&e.report_state==='NOT_AVAILABLE')).toBe(true);
  flows.push('explicit-confirmation-creates-two-drafts-no-jobs-or-original-mutation');
  const newJobs=[];for(const e of [pair.baseline,pair.candidate]){await page.goto(base+'/#experiments?id='+e.id);const response=page.waitForResponse(r=>r.url().endsWith('/experiments/'+e.id+'/runs')&&r.request().method()==='POST');await page.getByRole('button',{name:'启动回测',exact:true}).click();const r=await response;expect(r.status()).toBe(202);const j=await r.json();newJobs.push(j.id);await expect.poll(async()=>(await get('/jobs/'+j.id)).status,{timeout:60000}).toBe('SUCCEEDED');}
  flows.push('each-new-draft-explicitly-started-through-original-ui-and-real-worker');
  await page.goto(base+'/#experiments');await page.reload();await select([pair.baseline,pair.candidate]);
  const final=await get('/experiments/compare?ids='+pair.baseline.id+','+pair.candidate.id);expect(final.comparable).toBe(true);expect(final.comparison_fields.every(f=>f.status==='MATCH')).toBe(true);expect(final.method_differences.find(f=>f.field==='strategy').status).toBe('DIFFERENT');expect(final.conclusion).toBe('INCONCLUSIVE');expect(final).not.toHaveProperty('winner');expect(final).not.toHaveProperty('ranking');
  await expect(panel().getByText('已登记控制条件已知一致；方法差异须单独核查，不能据此证明策略有效。',{exact:false})).toBeVisible();
  const negative=final.items.find(e=>e.id===pair.candidate.id);expect(Number(negative.metrics.total_return)).toBeLessThan(0);const negativeText=(Number(negative.metrics.total_return)*100).toFixed(2)+'%';await expect(panel().locator('table').first().getByRole('row').filter({hasText:pair.candidate.id}).getByText(negativeText,{exact:true}).first()).toBeVisible();
  flows.push('completed-pair-control-fields-match-method-differences-and-negative-result-remain-no-winner');
  expect(sha(await originalFacts([baseline,candidate,draft,failed]))).toBe(originalHash);expect((await Promise.all([baseline,candidate].map(e=>get('/experiments/'+e.id+'/report')))).map(sha)).toEqual(reportHashes);expect((await get('/jobs/'+failedJob.id)).status).toBe('FAILED');
  flows.push('original-configs-manifests-reports-and-failure-preserved');
  const after=await get('/runtime-controls');expect(after.stopped).toBe(controls.stopped);expect(after.live_enabled).toBe(false);expect(errors).toEqual([]);flows.push('STOP-and-live-unchanged');
  Object.assign(evidence,{reference_id:reference.id,dataset_id:dataset.id,original_ids:[baseline.id,candidate.id,draft.id,failed.id],original_jobs:[baselineJob.id,candidateJob.id,failedJob.id],original_facts_sha256:originalHash,original_report_sha256:reportHashes,preview_hash:p.preview_hash,pair_ids:[pair.baseline.id,pair.candidate.id],new_jobs:newJobs,final_comparison:final});
  await page.screenshot({path:path.join(out,'cont38-experiment-comparison-browser.png'),fullPage:true});fs.writeFileSync(path.join(out,'cont38-experiment-comparison-browser-summary.json'),JSON.stringify({status:'PASS',data_scope:'SELF_AUTHORED_SYNTHETIC_FLAT_PRICES_AND_SPLIT_FAILURE_NO_EXTERNAL_CALLS',flows,evidence,page_errors:errors},null,2));console.log('PASS CONT38 experiment comparison and explicit paired reevaluation; '+flows.length+' flows');
 }catch(e){await page.screenshot({path:path.join(out,'cont38-experiment-comparison-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
