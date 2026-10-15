// Read current repository evidence through the real API/UI; never mutate source fixtures.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,output=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json'))).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:1000},locale:'zh-CN'}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 try{
  const unauth=await page.request.get(base+'/api/v1/engineering/evidence/report/download');
  if(unauth.status()!==401)throw Error('Unauthenticated evidence export must be rejected');
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  const currentResponse=page.waitForResponse(r=>r.url().endsWith('/engineering/evidence/report')&&r.request().method()==='GET');
  await page.getByRole('link',{name:'设置与审计',exact:true}).click();
  const response=await currentResponse;if(response.status()!==200)throw Error(await response.text());const report=await response.json();
  if(!['PASS','FAIL','UNVERIFIABLE'].includes(report.status)||!Number.isInteger(report.summary.issue_count))throw Error('Invalid report contract');
  const panel=page.locator('section').filter({has:page.getByRole('heading',{name:'当前工程证据核验',exact:true})});
  const displayStatus=report.summary.evidence_total===0&&report.status==='PASS'?'UNVERIFIABLE':report.status;
  await expect(panel.getByText(({PASS:'校验通过',FAIL:'未通过'})[displayStatus] || displayStatus,{exact:true}).first()).toBeVisible();
  await expect(panel.getByText('工程证据完整性不等于需求全部实现或策略有效。真实供应商、Windows 部署与前向观察仍需各自验收；实盘保持关闭。',{exact:true})).toBeVisible();
  const summaryCells=panel.locator('table').first().locator('tbody tr').first().locator('td');
  const values=['requirements_total','completed_requirements','evidence_total','valid_evidence','issue_count'];
  for(let i=0;i<values.length;i++)await expect(summaryCells.nth(i)).toHaveText(String(report.summary[values[i]]));
  if(report.summary.evidence_total===0)await expect(panel.getByText('当前没有可核验的登记证据，不能据此声明通过或完成。',{exact:true})).toBeVisible();
  if(report.issues.length)await expect(panel.getByText(report.issues[0].message,{exact:true}).first()).toBeVisible();
  const refreshed=page.waitForResponse(r=>r.url().endsWith('/engineering/evidence/report'));
  await page.getByRole('button',{name:'重新核验当前证据',exact:true}).click();
  const refreshedReport=await (await refreshed).json();
  if(new Date(refreshedReport.checked_at)<new Date(report.checked_at))throw Error('Report check time moved backwards');
  const downloadEvent=page.waitForEvent('download');
  const downloadResponse=page.waitForResponse(r=>r.url().endsWith('/engineering/evidence/report/download'));
  await page.getByRole('button',{name:'下载当前证据报告',exact:true}).click();
  const responseFile=await downloadResponse;if(responseFile.status()!==200||!responseFile.headers()['content-type'].includes('text/markdown'))throw Error('Expected current authenticated Markdown report');
  const download=await downloadEvent,target=path.join(output,'current-evidence-report.md');await download.saveAs(target);
  const body=fs.readFileSync(target),markdown=body.toString('utf8');
  if(body.length===0||!markdown.startsWith('# 项目证据核验报告\n'))throw Error('Downloaded bytes are not an evidence report');
  if(!/^#\s+.+/m.test(markdown)||!/^##\s+.+/m.test(markdown)||!markdown.includes(refreshedReport.status))throw Error('Report missing meaningful headings or actual status');
  for(const issue of refreshedReport.issues)if(!markdown.includes(issue.code))throw Error('Markdown omitted current issue code');
  for(const [label,key] of [['证据条数','evidence_total'],['有效证据','valid_evidence'],['问题数量','issue_count']])if(!markdown.includes(label+'：'+refreshedReport.summary[key]))throw Error('Markdown omitted exact current count: '+label);
  await page.screenshot({path:path.join(output,'current-evidence-panel.png'),fullPage:true});
  if(errors.length)throw Error(errors.join(';'));
  fs.writeFileSync(path.join(output,'evidence-browser-summary.json'),JSON.stringify({status:'PASS',actual_backend:true,report_status:report.status,summary:report.summary,checked_at:report.checked_at,download_sha256:crypto.createHash('sha256').update(body).digest('hex'),flows:['current-evidence-read-ui','current-evidence-refresh-ui','authenticated-current-markdown-export-ui'],source_mutation:false,page_errors:errors},null,2));
  console.log('PASS evidence UI chain: current report counts/issues, fresh refresh and authenticated current Markdown export');
 }catch(error){await page.screenshot({path:path.join(output,'evidence-browser-failure.png'),fullPage:true});throw error;}
 finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exit(1)});
