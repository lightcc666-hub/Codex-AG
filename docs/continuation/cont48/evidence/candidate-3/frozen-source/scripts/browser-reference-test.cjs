// Real UI reference -> snapshot -> worker report path, using existing synthetic demo rows only.
const fs=require('fs'),path=require('path');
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
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.getByRole('link',{name:'数据中心',exact:true}).click();
  await page.getByRole('button',{name:'导入参考版本',exact:true}).click();
  await page.getByLabel(/^已授权参考版本 JSON 文件/).setInputFiles({name:'synthetic-reference.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(reference))});
  const saved=page.waitForResponse(r=>r.url().endsWith('/data/reference-versions')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'校验并保存参考版本',exact:true}).click();
  const refResponse=await saved;if(refResponse.status()!==201)throw Error(await refResponse.text());const ref=await refResponse.json();
  await expect(page.getByText('参考版本已保存。来源声明尚未经外部核验。',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'导入数据',exact:true}).click();
  await page.getByLabel('快照名称',{exact:true}).fill('浏览器绑定日历快照');
  await page.getByLabel('原始来源',{exact:true}).fill('browser-owned-synthetic-fixture');
  await page.getByLabel('许可证 / 授权说明',{exact:true}).fill('SELF-AUTHORED');
  await page.getByLabel(/^数据性质/).selectOption('true');
  await expect(page.getByLabel(/^绑定参考版本/)).toHaveValue(ref.id);
  const bad=rows.map((r,i)=>i===0?{...r,symbol:'SH.600999'}:r);
  await page.getByLabel(/^选择本地文件/).setInputFiles({name:'bad-bars.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(bad))});
  const rejected=page.waitForResponse(r=>r.url().endsWith('/datasets/import')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'校验并发布快照',exact:true}).click();
  const rejection=await rejected;if(rejection.status()!==422)throw Error('Unknown symbol should fail closed');
  await expect(page.getByRole('alert').last()).toBeVisible();
  await page.getByLabel(/^选择本地文件/).setInputFiles({name:'bound-bars.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(rows))});
  const imported=page.waitForResponse(r=>r.url().endsWith('/datasets/import')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'校验并发布快照',exact:true}).click();
  const importedResponse=await imported;if(importedResponse.status()!==201)throw Error(await importedResponse.text());const snapshot=await importedResponse.json();
  if(snapshot.reference_version_id!==ref.id||snapshot.reference_provenance.provider_verified!==false)throw Error('Missing pinned provenance');
  await expect(page.getByText('数据校验完成，快照已发布。',{exact:true})).toBeVisible();
  await page.screenshot({path:path.join(output,'reference-bound-snapshot.png'),fullPage:true});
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
  const download=await promise;await download.saveAs(path.join(output,'reference-bound-report.json'));
  const report=JSON.parse(fs.readFileSync(path.join(output,'reference-bound-report.json')));
  if(report.manifest.reference_version_id!==ref.id||report.manifest.calendar!==ref.calendar_version||!report.synthetic)throw Error('Report lost reference lineage');
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(output,'reference-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,provider_verified:false,reference_id:ref.id,snapshot_id:snapshot.id,experiment_id:report.experiment_id,flows:['reference-import-ui','unknown-symbol-rejected-ui','bound-snapshot-ui','bound-worker-report-ui'],page_errors:errors},null,2));
  console.log('PASS reference UI chain: immutable reference, rejected unknown symbol, bound snapshot and real worker report');
 }catch(error){await page.screenshot({path:path.join(output,'reference-browser-failure.png'),fullPage:true});throw error;}
 finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exit(1)});
