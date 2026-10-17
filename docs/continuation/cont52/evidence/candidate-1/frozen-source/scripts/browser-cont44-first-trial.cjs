// Self-contained ordinary first-trial UI; real API and worker, never FINAL.
const fs=require('fs'),path=require('path');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))),token=tokens.owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[],finalReads=[],writes=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/final-report|scope=FULL/.test(r.url()))finalReads.push(r.url());if(r.method()==='POST')writes.push(r.url());});
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers:{Authorization:'Bearer '+token}});if(!r.ok())throw Error(await r.text());return r.json();}
 async function click(label,suffix){const w=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await page.getByRole('button',{name:label,exact:true}).click();const r=await w;if(!r.ok())throw Error(await r.text());return r.json();}
 try{
 await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.getByRole('button',{name:'开始首次合成日线试用',exact:true}).click();
 await page.getByLabel('首次试用名称',{exact:true}).fill('CONT44普通用户完整合成试用');await page.getByLabel('试用初始现金（元）',{exact:true}).fill('100000.00');await page.getByLabel('试用最大持有会话数',{exact:true}).fill('3');
 const preview=await click('预览首次试用协议','/first-trial/preview');await expect(page.getByRole('region',{name:'首次试用协议预览'})).toContainText('AFTER_COST');
 await page.getByLabel('确认合成试用数据和固定协议',{exact:true}).check();const trial=await click('登记首次试用（不运行）','/first-trial/register');if(trial.job)throw Error('Registration auto-started worker');
 const job=await click('明确运行首次开发期研究','/walk-forward-plans/'+trial.plan_id+'/development-runs');await expect.poll(async()=> (await get('/jobs/'+(job.job_id||job.id))).status,{timeout:60000}).toBe('SUCCEEDED');
 await page.getByLabel('报告区间日期',{exact:true}).fill(trial.period_date);await page.getByLabel('报告周期',{exact:true}).selectOption('MONTHLY');
 await click('预览覆盖与固定来源','/research-reports/preview');await page.getByLabel('确认固定报告来源与覆盖',{exact:true}).check();const report=await click('生成或复用固定报告','/research-reports');
 const saved=page.getByRole('region',{name:'已保存研究报告'});await expect(saved).toContainText('持仓周期统计');await expect(saved).toContainText('退出触发、成交与受阻');
 const before=writes.length;await page.reload();await expect(page.getByLabel('已有首次试用 ID',{exact:true})).toHaveValue(trial.id);await expect(page.getByRole('button',{name:'明确运行首次开发期研究',exact:true})).toBeDisabled();if(writes.length!==before)throw Error('Refresh auto-submitted');
 await page.getByRole('link',{name:'统一复现',exact:true}).click();await page.getByLabel('复现实验家族',{exact:true}).selectOption('PERIOD_REPORT');await page.getByLabel('复现来源对象 ID',{exact:true}).fill(report.id);
 const dl=page.waitForEvent('download');await page.getByRole('button',{name:'下载固定开发期复现包',exact:true}).click();const filename=path.join(out,'cont44-first-trial-reconstruction.json');await(await dl).saveAs(filename);const envelope=JSON.parse(fs.readFileSync(filename));
 // Capture the authenticated export SHA independently before reading/uploading the file.
 const trustedSha=(await page.getByTestId('reconstruction-export-sha').innerText()).trim();if(trustedSha!==envelope.bundle_sha256)throw Error('Export identity differs');
 await page.getByLabel('待核查复现包文件',{exact:true}).setInputFiles(filename);await expect(page.getByLabel('独立保存的可信 SHA256',{exact:true})).toHaveValue('');await page.getByLabel('独立保存的可信 SHA256',{exact:true}).fill(trustedSha);
 const verification=await click('明确执行复现核查','/reconstruction/verify');const verificationEvidence=path.join(out,'first-trial-verification-'+Date.now()+'.json');fs.writeFileSync(verificationEvidence,JSON.stringify(verification,null,2),{flag:'wx'});if(verification.status!=='EXACT'||verification.whole_experiment_reconstructed!==false||verification.live_authorized!==false)throw Error('Reconstruction status or authority mismatch: '+JSON.stringify({status:verification.status,difference_category:verification.difference_category,numerical_status:verification.numerical?.status,governance_status:verification.governance?.status,reason:verification.numerical?.reason||verification.governance?.reason,evidence:verificationEvidence}));await expect(page.getByRole('region',{name:'复现核查结果'})).toContainText('治理事实核对');
 await page.getByLabel('独立保存的可信 SHA256',{exact:true}).fill('0'.repeat(64));const rejected=await click('明确执行复现核查','/reconstruction/verify');if(rejected.status!=='REJECTED')throw Error('Wrong external SHA not rejected');
 if(errors.length||finalReads.length)throw Error(JSON.stringify({errors,finalReads}));fs.writeFileSync(path.join(out,'cont44-first-trial-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,synthetic:true,flows:['ordinary-preview-register-no-run','explicit-real-worker','fixed-monthly-position-exit-report','refresh-restores-no-write','explicit-development-export','external-SHA-upload-and-actual-reconstruction','wrong-SHA-rejected'],trial,report_id:report.id,verification,rejected,page_errors:errors,final_reads:finalReads},null,2));console.log('PASS CONT44 first trial: seven actual flows');
 }catch(e){await page.screenshot({path:path.join(out,'cont44-first-trial-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
