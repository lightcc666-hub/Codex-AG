// Real UI/API; full historical job results are read only and never replaced by summaries.
const fs=require('fs'),path=require('path'),crypto=require('crypto'),assert=require('assert/strict');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
const canonical=value=>JSON.stringify(value,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const sha=value=>crypto.createHash('sha256').update(canonical(value)).digest('hex');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR,runtime=process.env.ASHARE_BROWSER_VAR;
 const tokens=JSON.parse(fs.readFileSync(path.join(runtime,'auth_tokens.json'))),headers={Authorization:'Bearer '+tokens.owner};
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1500,height:1100},locale:'zh-CN'}),network=[],errors=[],flows=[],measurements={};
 page.on('request',r=>{const u=new URL(r.url());if(u.pathname.startsWith('/api/v1/jobs'))network.push({at:Date.now(),method:r.method(),path:u.pathname+u.search});});
 page.on('pageerror',e=>errors.push(e.message));
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});expect(r.ok()).toBe(true);return r.json();}
 async function dom(){return page.evaluate(()=>({nodes:document.getElementsByTagName('*').length,text_characters:document.body.textContent.length,job_json_nodes:[...document.querySelectorAll('.inline-details pre')].length}));}
 try {
  const before=await get('/runtime-controls');
  // Oracle requests use APIRequestContext, not page fetches; distinguish them from UI network evidence.
  const original=await get('/jobs'),summary=await get('/jobs?summary=true');
  expect(summary.projection).toBe('summary');
  const terminal=original.items.filter(j=>['SUCCEEDED','FAILED','CANCELLED'].includes(j.status));
  expect(terminal.length).toBeGreaterThan(0);
  terminal.sort((a,b)=>canonical(b).length-canonical(a).length);const job=terminal[0];
  const expected=await get('/jobs/'+job.id);assert.deepStrictEqual(expected,job);
  for(const item of summary.items){const full=original.items.find(j=>j.id===item.id);expect(full).toBeTruthy();for(const key of Object.keys(item))assert.deepStrictEqual(item[key],full[key]);expect(item).not.toHaveProperty('result');expect(item).not.toHaveProperty('payload');}
  measurements.oracle_full_list_bytes=Buffer.byteLength(JSON.stringify(original));measurements.summary_list_bytes=Buffer.byteLength(JSON.stringify(summary));measurements.selected_job={id:job.id,status:job.status,full_json_characters:JSON.stringify(job,null,2).length,canonical_sha256:sha(job)};
  flows.push('summary-preserves-status-error-attempt-fence-worker-lease-cancel-metadata');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.goto(base+'/#risk');
  const row=page.locator('tr').filter({has:page.getByText(job.id.slice(0,18),{exact:true})});await expect(row).toHaveCount(1);
  await expect.poll(()=>network.filter(r=>r.path==='/api/v1/jobs?summary=true').length,{timeout:12000}).toBeGreaterThanOrEqual(2);
  expect(network.every(r=>r.method==='GET'&&r.path==='/api/v1/jobs?summary=true')).toBe(true);
  measurements.closed=await dom();expect(measurements.closed.job_json_nodes).toBe(0);
  flows.push('ordinary-list-and-poll-use-summary-without-default-or-single-job-fetch','closed-details-do-not-render-full-job-json');
  const started=Date.now();await row.getByText('详情',{exact:true}).click();const pre=row.locator('pre');await expect(pre).toBeVisible({timeout:12000});
  const displayed=JSON.parse(await pre.textContent());assert.deepStrictEqual(displayed,expected);expect(sha(displayed)).toBe(sha(expected));
  measurements.first_open_ms=Date.now()-started;measurements.open=await dom();expect(network.filter(r=>r.path==='/api/v1/jobs/'+job.id)).toHaveLength(1);
  flows.push('explicit-open-fetches-complete-single-job-with-equal-canonical-hash');
  await row.getByText('详情',{exact:true}).click();await expect(row.locator('pre')).toHaveCount(0);measurements.reclosed=await dom();expect(measurements.reclosed.job_json_nodes).toBe(0);
  flows.push('close-unmounts-complete-json');
  await row.getByText('详情',{exact:true}).click();await expect(row.locator('pre')).toBeVisible({timeout:12000});
  const reopened=JSON.parse(await row.locator('pre').textContent());assert.deepStrictEqual(reopened,await get('/jobs/'+job.id));expect(sha(reopened)).toBe(sha(expected));
  expect(network.filter(r=>r.path==='/api/v1/jobs/'+job.id)).toHaveLength(2);
  expect(network.every(r=>r.path==='/api/v1/jobs?summary=true'||r.path==='/api/v1/jobs/'+job.id)).toBe(true);
  flows.push('reopen-refetches-full-detail-without-truncation');
  await row.getByText('详情',{exact:true}).click();await expect(row.locator('pre')).toHaveCount(0);
  const after=await get('/runtime-controls');expect(after.stopped).toBe(before.stopped);expect(after.live_enabled).toBe(false);expect(errors).toEqual([]);
  flows.push('STOP-and-live-unchanged');
  await page.screenshot({path:path.join(out,'cont37-job-details-browser.png'),fullPage:true});
  fs.writeFileSync(path.join(out,'cont37-job-details-browser-summary.json'),JSON.stringify({status:'PASS',scope:'SYNTHETIC_EXISTING_HISTORY_REAL_BROWSER_API_NO_PERFORMANCE_SLA',flows,measurements,page_errors:errors},null,2));
  console.log('PASS CONT37 lazy complete job details; '+flows.length+' flows');
 } catch(e){await page.screenshot({path:path.join(out,'cont37-job-details-failure.png'),fullPage:true});throw e;}
 finally{fs.writeFileSync(path.join(out,'cont37-job-details-network.json'),JSON.stringify(network,null,2));await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
