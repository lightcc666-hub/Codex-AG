// Raw bytes -> immutable per-prediction lineage -> dynamic withdrawal overlay.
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
  const calendar=[];
  for(let d=new Date(demo.start_date+'T00:00:00Z');d<=new Date(demo.end_date+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1)){
   for(const exchange of ['SH','SZ'])calendar.push({exchange,date:d.toISOString().slice(0,10),is_open:d.getUTCDay()!==0&&d.getUTCDay()!==6,available_at:'2024-01-01T00:00:00Z',reason:'Synthetic weekday calendar; not exchange evidence'});
  }
  const reference={name:'浏览器合成主数据日历',source:'browser-owned-synthetic-fixture',source_version:'cont02-v1',source_document:'fixture://browser-reference',license:'SELF-AUTHORED',synthetic:true,provenance:'synthetic_fixture',coverage_start:demo.start_date,coverage_end:demo.end_date,calendar,instruments:demo.symbols.map(symbol=>({instrument_id:'ins_'+symbol.replace('.','_'),exchange:symbol.slice(0,2),local_code:symbol.slice(3),listed_at:'2000-01-01',name_history:[{name:'合成证券'+symbol,effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}],status_history:[{status:'TRADING',effective_from:'2000-01-01',available_at:'2000-01-01T00:00:00Z'}]}))};
  const refRequest=await page.request.post(base+'/api/v1/data/reference-versions',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:reference});
  if(refRequest.status()!==201)throw Error(await refRequest.text());const ref=await refRequest.json();
  const bytes=Buffer.from(JSON.stringify(rows.map(r=>({...r,amount:'123456.00',amount_unit:'CNY',price_unit:'CNY_PER_SHARE'}))));
  const original=await post('/data/raw-files',{file_name:'synthetic-prediction-input.json',format:'json',content_base64:bytes.toString('base64'),source:'browser-owned-synthetic-lineage',license:'SELF-AUTHORED',synthetic:true});
  const normalized=await post('/data/normalization-runs',{raw_file_id:original.id,name:'逐预测原始输入快照',reference_version_id:ref.id,units:{volume:'shares',amount:'CNY',price:'CNY_PER_SHARE'},converter_version:'daily-units-v1'});
  const dataset=await get('/datasets/'+normalized.dataset_id);
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('link',{name:'AI 研究',exact:true}).click();
  await page.getByLabel('模型研究名称',{exact:true}).fill('逐预测血缘真实worker');await page.getByLabel(/^模型训练快照/).selectOption(dataset.id);
  const model=await click(page,'创建本地训练实验','/model-experiments');const row=page.getByRole('row').filter({hasText:'逐预测血缘真实worker'});await click(row,'启动训练','/model-experiments/'+model.id+'/runs');
  await expect.poll(async()=> (await get('/model-experiments/'+model.id)).status,{timeout:35000}).toBe('COMPLETED');
  await page.getByLabel(/^预测使用的数据快照/).selectOption(dataset.id);
  const batch=await click(page,'生成并保存预测血缘','/model-experiments/'+model.id+'/predict');await expect(page.getByText('不可变批次：'+batch.batch_id,{exact:true})).toBeVisible();
  const first=await get('/predictions/'+batch.batch_id+'/lineage');if(!first.lineage.dataset_branches||first.lineage.features.length!==batch.rows.length)throw Error('Missing raw/data/feature branches');
  await page.getByLabel(/^选择具体预测行/).selectOption('1');await expect(page.getByText(new RegExp('预测身份：'+batch.rows[1].prediction_id))).toBeVisible();
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'导出血缘与当前状态',exact:true}).click();await (await download).saveAs(path.join(out,'prediction-lineage-before-withdrawal.json'));
  const reportBefore=await get('/model-experiments/'+model.id);const artifactBefore=await get('/model-experiments/'+model.id+'/artifact');
  await post('/data/snapshots/'+dataset.id+'/withdraw',{reason:'合成验收：原始单位声明需重新审查',expected_sha256:dataset.sha256});
  await expect(page.getByText('合成验收：原始单位声明需重新审查',{exact:false}).first()).toBeVisible({timeout:12000});
  const after=await get('/predictions/'+batch.batch_id+'/lineage');const reportAfter=await get('/model-experiments/'+model.id);const artifactAfter=await get('/model-experiments/'+model.id+'/artifact');
  if(!equal(first.lineage,after.lineage)||after.reassessment.new_runs_allowed!==false||!equal(artifactBefore,artifactAfter)||reportBefore.result_sha256!==reportAfter.result_sha256)throw Error('Withdrawal rewrote immutable history or failed overlay');
  const rejection=page.waitForResponse(r=>r.url().endsWith('/model-experiments/'+model.id+'/predict')&&r.request().method()==='POST');await page.getByRole('button',{name:'生成并保存预测血缘',exact:true}).click();if((await rejection).status()!==409)throw Error('Withdrawn input allowed new prediction');await expect(page.getByRole('alert').first()).toBeVisible();
  if(errors.length)throw Error(errors.join(';'));fs.writeFileSync(path.join(out,'prediction-lineage-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['normalized-raw-model-worker-ui','persistent-per-prediction-feature-drilldown-ui','lineage-authenticated-export-ui','withdrawal-overlay-preserves-history-ui','withdrawn-input-blocks-new-prediction-ui'],model_id:model.id,batch_id:batch.batch_id,dataset_id:dataset.id,raw_file_id:original.id,normalization_id:normalized.id,lineage_before:first,lineage_after:after,page_errors:errors},null,2));console.log('PASS prediction lineage: five real browser flows with immutable history and withdrawal');
 }catch(e){await page.screenshot({path:path.join(out,'prediction-lineage-browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
