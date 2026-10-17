// Original synthetic bytes -> unit correction -> snapshot -> actual worker report.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL;
 const output=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:1000},locale:'zh-CN'});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 try{
  const headers={Authorization:'Bearer '+token};
  const list=await (await page.request.get(base+'/api/v1/datasets',{headers})).json();
  const demo=list.items.find(x=>x.synthetic&&x.source==='deterministic-synthetic-fixture-v1');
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
  const columns=['symbol','date','open','high','low','close','volume','amount','available_at','volume_unit','amount_unit','price_unit'];
  const original=Buffer.from('\uFEFF'+columns.join(',')+'\r\n'+rows.map(r=>[r.symbol,r.date,r.open,r.high,r.low,r.close,String(r.volume/100),'123.456',r.available_at,'lots','THOUSAND_CNY','CNY_PER_SHARE'].join(',')).join('\r\n')+'\r\n');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.getByRole('link',{name:'数据中心',exact:true}).click();
  await page.getByLabel('原始行情文件',{exact:true}).setInputFiles({name:'synthetic-lots-thousands.csv',mimeType:'text/csv',buffer:original});
  await page.getByLabel(/^原始文件格式/).selectOption('csv');
  await page.getByLabel('原文件来源',{exact:true}).fill('browser-owned-synthetic-raw-fixture');
  await page.getByLabel('原文件授权说明',{exact:true}).fill('SELF-AUTHORED');
  await page.getByLabel(/^原文件数据性质/).selectOption('true');
  await page.getByLabel('换算快照名称',{exact:true}).fill('浏览器原文件换算快照');
  await page.getByLabel(/^换算参考版本/).selectOption(ref.id);
  for(const label of ['原始成交量单位','原始成交额单位','原始价格单位'])await expect(page.getByLabel(new RegExp('^'+label))).toHaveValue('');
  await page.getByLabel(/^原始成交量单位/).selectOption('shares');
  await page.getByLabel(/^原始成交额单位/).selectOption('THOUSAND_CNY');
  await page.getByLabel(/^原始价格单位/).selectOption('CNY_PER_SHARE');
  let rawWrites=0;page.on('request',r=>{if(r.url().endsWith('/data/raw-files')&&r.method()==='POST')rawWrites++;});
  const rawSaved=page.waitForResponse(r=>r.url().endsWith('/data/raw-files')&&r.request().method()==='POST');
  const rejected=page.waitForResponse(r=>r.url().endsWith('/data/normalization-runs')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'保存原文件并换算',exact:true}).click();
  const rawResponse=await rawSaved;if(rawResponse.status()!==201)throw Error(await rawResponse.text());const rawFile=await rawResponse.json();
  const rejection=await rejected;if(rejection.status()!==422||!JSON.stringify(await rejection.json()).includes('UNIT_CONFLICT'))throw Error('Conflicting unit declaration should fail closed');
  await expect(page.getByText('原文件已不可变保存：'+rawFile.id,{exact:false})).toBeVisible();
  await expect(page.getByLabel('原始行情文件',{exact:true})).toBeDisabled();
  await expect(page.getByRole('alert').filter({hasText:'单位'}).first()).toBeVisible();
  await page.getByLabel(/^原始成交量单位/).selectOption('lots');
  await expect(page.getByLabel(/^确认原文件每手股数/)).toHaveValue('');
  await page.getByLabel(/^确认原文件每手股数/).selectOption('100');
  const normalized=page.waitForResponse(r=>r.url().endsWith('/data/normalization-runs')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'使用保留原文件重新换算',exact:true}).click();
  const normalizedResponse=await normalized;if(normalizedResponse.status()!==201)throw Error(await normalizedResponse.text());const normalization=await normalizedResponse.json();
  if(rawWrites!==1||normalization.lineage.raw_file_id!==rawFile.id)throw Error('Correction did not retain original file');
  const snapshot=await (await page.request.get(base+'/api/v1/datasets/'+normalization.dataset_id,{headers})).json();
  const normalizedRows=await (await page.request.get(base+'/api/v1/datasets/'+snapshot.id+'/rows',{headers})).json();
  if(normalizedRows.items.some((r,i)=>r.volume!==rows[i].volume||Number(r.amount_cny)!==123456))throw Error('Unit conversion mismatch');
  if(!snapshot.synthetic||snapshot.normalization_lineage.raw_sha256!==crypto.createHash('sha256').update(original).digest('hex'))throw Error('Missing original byte/synthetic provenance');
  const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'下载已保留原文件',exact:true}).click();
  const originalDownload=await downloaded;const originalPath=path.join(output,'raw-original-download.csv');await originalDownload.saveAs(originalPath);
  if(!fs.readFileSync(originalPath).equals(original))throw Error('Original byte download changed BOM/newlines/content');
  const replayResponse=page.waitForResponse(r=>r.url().endsWith('/replay')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'重放原始文件核验摘要',exact:true}).click();
  const replay=await (await replayResponse).json();if(replay.status!=='PASS'||replay.dataset_id!==snapshot.id)throw Error('Replay mismatch');
  await page.screenshot({path:path.join(output,'raw-normalized-snapshot.png'),fullPage:true});
  await page.getByRole('link',{name:'策略实验',exact:true}).click();
  await page.getByRole('button',{name:'创建实验',exact:true}).click();
  await page.getByLabel('实验名称',{exact:true}).fill('浏览器参考版本研究');
  const selects=page.locator('select');
  // Use the snapshot option rather than relying on list ordering.
  const datasetSelect=selects.filter({has:page.locator('option[value="'+snapshot.id+'"]')});
  await datasetSelect.selectOption(snapshot.id);
  await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByRole('button',{name:'下一步',exact:true}).click();
  await page.getByRole('button',{name:'确认创建实验',exact:true}).click();
  await page.getByRole('button',{name:'启动回测',exact:true}).click();
  await expect(page.getByRole('heading',{name:'研究净值',exact:true})).toBeVisible({timeout:35000});
  const promise=page.waitForEvent('download');await page.getByRole('button',{name:'完整 JSON',exact:true}).click();
  const download=await promise;await download.saveAs(path.join(output,'raw-bound-report.json'));
  const report=JSON.parse(fs.readFileSync(path.join(output,'raw-bound-report.json')));
  if(report.manifest.reference_version_id!==ref.id||report.manifest.calendar!==ref.calendar_version||!report.synthetic)throw Error('Report lost reference lineage');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(output,'raw-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,provider_verified:false,reference_id:ref.id,snapshot_id:snapshot.id,experiment_id:report.experiment_id,raw_file_id:rawFile.id,normalization_id:normalization.id,raw_sha256:snapshot.normalization_lineage.raw_sha256,raw_upload_count:rawWrites,flows:['raw-byte-upload-ui','unit-conflict-rejected-ui','retained-original-corrected-units-ui','exact-byte-download-ui','replay-ui','normalized-worker-report-ui'],page_errors:errors},null,2));
  console.log('PASS raw UI chain: original bytes, unit rejection/correction, exact download, replay and real worker report');
 }catch(error){await page.screenshot({path:path.join(output,'raw-browser-failure.png'),fullPage:true});throw error;}
 finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exit(1)});
