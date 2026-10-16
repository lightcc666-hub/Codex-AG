// Parent-managed services; ordinary UI cash-flow/report journey. No real market data.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR,varDir=process.env.ASHARE_BROWSER_VAR;
 if(!base||!out||!varDir)throw Error('Parent-managed URL, evidence and runtime required');
 const token=JSON.parse(fs.readFileSync(path.join(varDir,'auth_tokens.json'))).owner,headers={Authorization:'Bearer '+token};
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1600,height:1100},locale:'zh-CN'});
 const errors=[],forbidden=[],responses=[],flows=[];let accountId,reportId;
 const sessions=['2026-01-30','2026-02-02'],evidence=crypto.createHash('sha256').update('CONT49 self-authored synthetic pure cash; no securities or real transfer').digest('hex');
 const save=(name,value)=>fs.writeFileSync(path.join(out,name),JSON.stringify(value,null,2),{flag:'wx'});
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(/final-report|scope=FULL|final-evaluations/.test(r.url()))forbidden.push(r.url());});
 async function api(url,data,status=200){const r=data===undefined?await page.request.get(base+'/api/v1'+url,{headers}):await page.request.post(base+'/api/v1'+url,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data});const value=await r.json();if(!r.ok()&&r.status()!==status)throw Error(url+' '+JSON.stringify(value));return value;}
 async function click(label,url,scope=page,status){
  const waiting=page.waitForResponse(r=>r.url().endsWith(url)&&r.request().method()==='POST');
  await scope.getByRole('button',{name:label,exact:true}).click();const response=await waiting,value=await response.json();
  const record={label,url,status:response.status(),request:response.request().postDataJSON(),value};responses.push(record);save('cont49-response-'+responses.length+'.json',record);
  if(status?response.status()!==status:!response.ok())throw Error(url+' '+JSON.stringify(value));return value;
 }
 async function cash(direction,amount,session,time,key){
  const prefix='登记模拟入出金：';
  for(const [name,value]of [['正数金额 / 元',amount],['声明会话',session],['资金发生时点（含时区 ISO，与上海会话同日）',session+'T'+time+':00+08:00'],['资金来源唯一键（不可重复）',key],['来源证据 SHA256（用户声明）',evidence],['事实与理由','CONT49 explicit synthetic capital; never bank transfer']])await page.getByLabel(prefix+name,{exact:true}).fill(value);
  await page.getByLabel(prefix+'方向',{exact:true}).selectOption(direction);
  await page.getByRole('button',{name:'核对登记模拟入出金账本基线',exact:true}).click();
  await expect(page.getByRole('button',{name:'提交登记模拟入出金',exact:true})).toBeEnabled();
  return click('提交登记模拟入出金','/accounts/'+accountId+'/cash-flows');
 }
 async function policy(enabled,boundary){
  const fieldset=page.getByRole('group',{name:'后续报告开关（可全部关闭）',exact:true});
  for(const [key,label]of [['DAILY','日'],['WEEKLY','周'],['MONTHLY','月']])await fieldset.getByRole('checkbox',{name:label,exact:true}).setChecked(enabled.includes(key));
  await page.getByLabel('登记近似政策',{exact:true}).selectOption('NONE');
  await page.getByLabel('政策生效界线会话',{exact:true}).fill(boundary);await page.getByLabel('政策来源证据 SHA256',{exact:true}).fill(evidence);
  await page.getByRole('button',{name:'核对政策登记基线',exact:true}).click();await expect(page.getByRole('button',{name:'登记持久报告政策',exact:true})).toBeEnabled();
  return click('登记持久报告政策','/accounts/'+accountId+'/period-report-policies');
 }
 async function point(kind,eventId,session,time){
  await page.getByLabel('新检查点类型',{exact:true}).selectOption(kind);
  await page.getByLabel('新检查点账本事件',{exact:true}).selectOption(eventId);
  await page.getByLabel('新检查点声明会话',{exact:true}).selectOption(session);
  await page.getByLabel('新检查点时点（含时区 ISO）',{exact:true}).fill(session+'T'+time+':00+08:00');
  await page.getByRole('button',{name:'添加所选检查点',exact:true}).click();
 }
 function safeAuthority(value){if(value.current_authority_restored!==false||value.live_authorized!==false||value.promotion_approved!==false||value.market_permission!=='UNKNOWN')throw Error('Historical verifier expanded authority');}
 async function download(label,filename,testid,anchorFilename){
  const waiting=page.waitForEvent('download');await page.getByRole('button',{name:label,exact:true}).click();
  const file=path.join(out,filename);await(await waiting).saveAs(file);
  const anchorText=(await page.getByTestId(testid).innerText()).trim(),matches=anchorText.match(/[a-f0-9]{64}/g);if(!matches||matches.length!==1)throw Error('Missing unambiguous independent UI anchor');const anchor=matches[0];
  const envelope=JSON.parse(fs.readFileSync(file));if(envelope.expected_sha256!==anchor||typeof envelope.canonical_snapshot_json!=='string'||crypto.createHash('sha256').update(envelope.canonical_snapshot_json).digest('hex')!==anchor)throw Error('Downloaded canonical bytes do not match independent UI SHA');
  save(anchorFilename,{sha256:anchor,origin:'AUTHENTICATED_EXPORT_UI'});return {file,anchor,envelope};
 }
 async function verify(item,expectedStatus){
  await page.getByLabel('周期报告或完整历史文件',{exact:true}).setInputFiles(item.file);
  await page.getByLabel('独立保存的周期报告 SHA256',{exact:true}).fill(item.anchor);
  const result=await click('独立核查资金流调整周期报告','/accounts/period-reports/verify');
  if(result.status!==expectedStatus)throw Error('Unexpected verification '+JSON.stringify(result));safeAuthority(result);return result;
 }
 try{
  await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
  await page.goto(base+'/#portfolio');await page.getByRole('button',{name:'创建影子账户',exact:true}).click();
  await page.getByLabel('账户名称',{exact:true}).fill('CONT49普通用户纯现金合成账户');await page.getByLabel('初始模拟资金 / 元',{exact:true}).fill('0');
  const account=await click('创建模拟账户','/accounts');accountId=account.id;
  await page.goto(base+'/#portfolio?id='+encodeURIComponent(accountId));
  await page.locator('summary').filter({hasText:/^固定 FIFO 成本与模拟协议$/}).click();
  await page.getByLabel('固定 FIFO 成本与模拟协议：声明交易会话（每行一个 YYYY-MM-DD）',{exact:true}).fill(sessions.join('\n'));
  await page.getByLabel('固定 FIFO 成本与模拟协议：日历来源说明',{exact:true}).fill('CONT49 self-declared synthetic sessions; not exchange calendar certification');
  await page.getByRole('button',{name:'核对固定 FIFO 成本与模拟协议账本基线',exact:true}).click();
  await click('提交固定 FIFO 成本与模拟协议','/accounts/'+accountId+'/lifecycle-protocol');
  await page.locator('summary').filter({hasText:/^登记模拟入出金$/}).click();
  const initial=await cash('DEPOSIT','1000.00',sessions[0],'10:00','cont49-initial-capital');if(initial.cash_after_cny!=='1000.00')throw Error('Initial cash mismatch');
  const firstPolicy=await policy(['DAILY','WEEKLY','MONTHLY'],sessions[0]);
  const deposit=await cash('DEPOSIT','500.00',sessions[1],'10:00','cont49-deposit');
  const withdrawal=await cash('WITHDRAWAL','200.00',sessions[1],'11:00','cont49-withdrawal');
  if(deposit.cash_after_cny!=='1500.00'||withdrawal.cash_after_cny!=='1300.00')throw Error('Capital bridge mismatch');
  flows.push('ordinary-account-and-explicit-capital-in-out','persistent-policy-before-reporting-period-flows');
  await page.getByRole('button',{name:'核对周期报告账本基线和事件',exact:true}).click();
  await expect(page.getByLabel('新检查点账本事件',{exact:true}).locator('option[value="'+initial.event_id+'"]')).toHaveCount(1);
  await point('INITIAL',initial.event_id,sessions[0],'15:00');
  await point('FLOW',deposit.event_id,sessions[1],'10:00');
  await point('FLOW',withdrawal.event_id,sessions[1],'11:00');
  await point('SESSION_END',withdrawal.event_id,sessions[1],'15:00');
  await page.getByLabel('周期报告来源证据 SHA256（用户声明）',{exact:true}).fill(evidence);
  await page.getByLabel('报告使用的已登记政策',{exact:true}).selectOption(firstPolicy.id);
  const report=await click('固定资金流调整收益报告','/accounts/'+accountId+'/period-reports');reportId=report.id;
  const request=responses.at(-1).request,calculation=report.snapshot.output.calculation;
  if(calculation.total_return!=='0.000000000000'||calculation.maximum_drawdown!=='0.000000000000')throw Error('Capital was incorrectly treated as investment return');
  if(JSON.stringify(Object.keys(report.snapshot.visible_periods).sort())!==JSON.stringify(['DAILY','MONTHLY','WEEKLY']))throw Error('Initial period coverage incomplete');
  await expect(page.getByRole('heading',{name:'周收益',exact:true})).toBeVisible();await expect(page.getByRole('heading',{name:'月收益',exact:true})).toBeVisible();
  flows.push('ordinary-event-anchored-cash-valuation-checkpoints','immutable-daily-weekly-monthly-zero-return');
  const exported=await download('导出资金流调整周期报告','cont49-period-report.json','period-report-export-sha','cont49-period-report-anchor.json');
  await expect(page.getByLabel('独立保存的周期报告 SHA256',{exact:true})).toHaveValue('');
  const verifiedReport=await verify(exported,'VERIFIED_HISTORICAL_PERIOD_REPORT');flows.push('actual-report-download-manual-independent-sha-verification');
  const nextPolicy=await policy(['DAILY','MONTHLY'],sessions[1]);
  await page.getByLabel('报告使用的已登记政策',{exact:true}).selectOption(nextPolicy.id);
  await page.getByRole('button',{name:'核对周期报告账本基线和事件',exact:true}).click();
  const noWeekly=await click('固定资金流调整收益报告','/accounts/'+accountId+'/period-reports');
  if(noWeekly.id===reportId||'WEEKLY' in noWeekly.snapshot.visible_periods)throw Error('Disabled weekly output persisted or old report overwritten');
  await expect(page.getByRole('heading',{name:'周收益',exact:true})).toHaveCount(0);
  await page.getByLabel('读取资金流调整历史报告',{exact:true}).selectOption(reportId);
  await expect(page.getByRole('heading',{name:'周收益',exact:true})).toBeVisible();
  const retained=await api('/accounts/'+accountId+'/period-reports/'+reportId);
  save('cont49-retained-report-readback.json',{created:report,retained});
  assert.deepStrictEqual(retained,report,'Policy change rewrote retained report content');
  assert.equal(retained.expected_sha256,exported.anchor,'Retained report lost its independent anchor');
  flows.push('disable-weekly-new-report-and-retain-original-history');
  const priorCount=(await api('/accounts/'+accountId+'/period-reports')).items.length;
  const bad=await page.request.post(base+'/api/v1/accounts/'+accountId+'/period-reports',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:{...request,business_key:'cont49-rejected-old-policy'}});
  const rejectedPolicy=await bad.json();save('cont49-rejected-old-policy.json',{status:bad.status(),value:rejectedPolicy});
  if(bad.status()!==409||(await api('/accounts/'+accountId+'/period-reports')).items.length!==priorCount)throw Error('Old policy unexpectedly created a report');
  flows.push('superseded-policy-request-rejected-without-new-report');
  const history=await download('导出完整周期报告历史','cont49-period-history.json','period-history-export-sha','cont49-period-history-anchor.json');
  if(history.envelope.snapshot.account_id!==accountId||history.envelope.snapshot.reports.length!==2)throw Error('Incomplete current-account history');
  const verifiedHistory=await verify(history,'VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY');flows.push('actual-complete-history-download-and-independent-verification');
  await page.getByLabel('独立保存的周期报告 SHA256',{exact:true}).fill('0'.repeat(64));
  const rejectedAnchor=await click('独立核查资金流调整周期报告','/accounts/period-reports/verify',page,409);
  const finalState=await api('/accounts/'+accountId+'/lifecycle');
  if(finalState.event_head_sha256!==withdrawal.event_head_sha256||(await api('/accounts/'+accountId+'/period-reports')).items.length!==2)throw Error('Historical verification changed ledger/report history');
  flows.push('wrong-anchor-rejected-with-ledger-and-reports-unchanged');
  await page.screenshot({path:path.join(out,'cont49-period-report.png'),fullPage:true});if(errors.length||forbidden.length)throw Error(JSON.stringify({errors,forbidden}));
  save('cont49-browser-summary.json',{status:'PASS',actual_backend:true,mode:'LOCAL_SIM',account_id:accountId,report_id:reportId,subsequent_report_id:noWeekly.id,initial,deposit,withdrawal,first_policy_id:firstPolicy.id,current_policy_id:nextPolicy.id,calculation,verified_report:verifiedReport,verified_history:verifiedHistory,rejected_policy:rejectedPolicy,rejected_anchor:rejectedAnchor,download_files:{report:'cont49-period-report.json',report_anchor:'cont49-period-report-anchor.json',history:'cont49-period-history.json',history_anchor:'cont49-period-history-anchor.json'},page_errors:errors,forbidden,flows,limitations:['PURE_CASH_CHECKPOINTS_NO_SECURITY_PRICE_CLAIM','REJECTED_OLD_POLICY_REQUEST_USES_DIRECT_API_BECAUSE_UI_ONLY_OFFERS_CURRENT_POLICY','SELF_DECLARED_SYNTHETIC_SESSIONS_NOT_REAL_MARKET_DATA','NO_REAL_TRANSFER_FORWARD_BACKUP_OR_CRASH_CLAIM']});
  console.log('PASS CONT49 capital flows, persistent policy, immutable period reports and anchored history');
 }catch(error){const stamp=Date.now();save('cont49-failure-'+stamp+'.json',{message:String(error),account_id:accountId,report_id:reportId,responses,page_errors:errors,forbidden,completed_flows:flows});await page.screenshot({path:path.join(out,'cont49-failure-'+stamp+'.png'),fullPage:true}).catch(()=>{});throw error;}finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
