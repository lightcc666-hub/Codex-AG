// Real API and UI. Any prepared search material must retain its synthetic transport provenance.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR,tokens=JSON.parse(fs.readFileSync(path.join(process.env.ASHARE_BROWSER_VAR,'auth_tokens.json')));
 const fixture=process.env.ASHARE_CONT24_FIXTURE?JSON.parse(fs.readFileSync(process.env.ASHARE_CONT24_FIXTURE)):null;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const page=await browser.newPage({viewport:{width:1500,height:1000},locale:'zh-CN'}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const headers={Authorization:'Bearer '+tokens.owner};
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers});if(!r.ok())throw Error(await r.text());return r.json();}
 async function click(label,suffix,status){const waiting=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST');await page.getByRole('button',{name:label,exact:true}).click();const r=await waiting;expect(r.status()).toBe(status);return r.json();}
 try{
  const before=await get('/runtime-controls');await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.researcher);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.goto(base+'/#library');
  const flows=[],evidence={};
  if(!fixture){
   expect((await get('/connectors/capabilities')).remote_enabled).toBe(false);
   const sources=(await get('/sources')).items,source=sources.find(s=>s.id==='github'||s.id==='src_github'||s.name==='GitHub');if(!source)throw Error('Missing registered GitHub source');
   await page.getByLabel('检索来源 '+source.id,{exact:true}).check();await page.getByLabel('来源检索关键词',{exact:true}).fill('CONT24 default-disabled synthetic acceptance query');
   const run=await click('提交来源检索','/retrieval-runs',202);expect(run.id).toBeTruthy();
   const detail=await get('/retrieval-runs/'+run.id);expect(JSON.stringify(detail)).toMatch(/BLOCKED|REMOTE_DISABLED/);
   await page.reload();await expect(page.getByRole('cell',{name:run.id,exact:true})).toBeVisible();
   await expect(page.getByRole('button',{name:'导入选中的检索记录',exact:true})).toHaveCount(0);
   evidence.run=detail;flows.push('default-disabled-retrieval-persisted-and-refresh-no-false-results');
  }else{
   const selection=await get('/connectors/searches/'+fixture.search_id+'/selection');if(selection.result.evidence_mode!=='SYNTHETIC_FIXTURE')throw Error('Prepared fixture must retain synthetic transport label');
   await page.getByLabel('已发布检索页',{exact:true}).selectOption(fixture.search_id);await expect(page.getByText('SYNTHETIC_FIXTURE',{exact:true})).toBeVisible();
   const record=selection.items[0];if(!record)throw Error('Prepared result missing record');await page.getByLabel('选择检索记录 '+record.record_id,{exact:true}).check();
   const imported=await click('导入选中的检索记录','/connectors/searches/'+fixture.search_id+'/imports',200);const row=imported.items[0];expect(row.item_id).toBeTruthy();expect(row.source_record_id).toBeTruthy();
   await page.reload();await expect(page.getByLabel('已发布检索页',{exact:true})).toHaveValue(fixture.search_id);await page.getByLabel('选择检索记录 '+record.record_id,{exact:true}).check();
   const repeated=await click('导入选中的检索记录','/connectors/searches/'+fixture.search_id+'/imports',200);expect(repeated.items[0].item_id).toBe(row.item_id);expect(repeated.items[0].source_record_id).toBe(row.source_record_id);
   evidence.selection=selection;evidence.imported=imported;evidence.repeated=repeated;flows.push('published-search-explicit-selection-import-and-permanent-dedup-refresh');
   if(fixture.second_search_id){
    const next=await click('按原查询继续下一页','/connectors/searches/'+fixture.search_id+'/continue',202);expect(next.search_id).toBe(fixture.second_search_id);evidence.continuation=next;
    await page.getByLabel('已发布检索页',{exact:true}).selectOption(fixture.second_search_id);
    const second=await get('/connectors/searches/'+fixture.second_search_id+'/selection');await page.getByLabel('选择检索记录 '+second.items[0].record_id,{exact:true}).check();
    evidence.second_import=await click('导入选中的检索记录','/connectors/searches/'+fixture.second_search_id+'/imports',200);expect(evidence.second_import.items[0].item_id).toBe(row.item_id);expect(evidence.second_import.items[0].source_record_id).toBe(row.source_record_id);
    flows.push('second-published-page-explicit-import-preserves-work-identity');
   }
   await page.goto(base+'/#library?id='+row.item_id);await page.getByText('从原文建立可追溯证据',{exact:true}).click();await page.getByLabel('证据原文版本',{exact:true}).selectOption(fixture.version_id);await page.getByLabel('证据原文解析',{exact:true}).selectOption(fixture.parse_id);
   const original=await page.getByLabel('绑定的精确原文',{exact:true}).inputValue();expect(original.length).toBeGreaterThan(0);await page.getByLabel('证据类型',{exact:true}).selectOption('LIMITATION');await page.getByLabel('由原文支持的主张',{exact:true}).fill('人工中文工程验收注释：README说明项目，不证明本地组合盈利；此为角色操作测试，尚无人类语义复核。');
   const quote=await click('保存证据引用','/research-items/'+row.item_id+'/evidence',201);expect(quote.parse_id).toBe(fixture.parse_id);expect(JSON.stringify(quote)).toContain(fixture.source_sha256);
   await page.getByLabel('接入卡原文版本',{exact:true}).selectOption(fixture.version_id);await page.getByLabel('技术接入目标模块',{exact:true}).selectOption('PORTFOLIO');await page.getByLabel('接入卡实际实现版本',{exact:true}).selectOption(fixture.policy_id);
   const texts={'输入数据':'真实公开README与明确合成市场夹具','数据可用时点与约束':'仅冻结实验时点数据；公开原文并非历史盲测证据','输出类型':'原件证据与固定政策配置引用','与现有方法的差异':'无方法改进声明，只演示软件引用流程','额外依赖':'不执行Qlib来源代码，无新增依赖','计算成本与预算':'本地有界比较，无外部模型付费','预期研究或工程效果':'仅工程可追溯，不预期盈利','失败条件':'绑定、摘要或来源资格不一致即阻止','明确回退目标':fixture.policy_id,'原文方法与公式条件':original,'本系统适配假设':'未完成原论文复现，合成行情不能证明实盘表现'};
   for(const [label,value] of Object.entries(texts))await page.getByLabel('接入卡：'+label,{exact:true}).fill(value);
   await page.getByLabel(/^接入卡原文证据 ID/).fill(quote.id);const card=await click('发布版本化技术接入卡','/research-items/'+row.item_id+'/integration-cards',201);
   await page.getByLabel('实验关联接入卡',{exact:true}).selectOption(card.id);await page.getByLabel('关联真实比较配置',{exact:true}).selectOption(fixture.comparison_id);const link=await click('绑定资料与比较配置','/research-items/'+row.item_id+'/experiment-links',201);expect(link.registration_timing).toBe('RETROSPECTIVE_ANNOTATION');
   await page.getByLabel('申请使用的接入卡',{exact:true}).selectOption(card.id);await page.getByLabel('采用申请实验比较',{exact:true}).selectOption(fixture.comparison_id);
   for(const [label,value] of [['比较绑定的策略版本',fixture.strategy_version],['实际资源成本','实际本地比较，外部费用未发生'],['兼容性','绑定同一真实冻结政策'],['采用风险','真实README不证明合成实验有效'],['采用回退目标',fixture.policy_id]])await page.getByLabel(label,{exact:true}).fill(value);
   await page.getByLabel('申请证据等级',{exact:true}).selectOption('E0');await page.getByLabel('申请结果状态',{exact:true}).selectOption('RESEARCH_ONLY');const proposal=await click('提交技术采用申请','/research-items/'+row.item_id+'/adoptions',201);expect(proposal.status).toBe('REQUESTED');
   await page.getByLabel('来源变化类型',{exact:true}).selectOption('MAJOR_REVISION');await page.getByLabel('变更影响版本 '+fixture.version_id,{exact:true}).check();await page.getByLabel('来源通知 HTTPS 地址',{exact:true}).fill('https://example.com/cont24/synthetic-review-notice');await page.getByLabel('人工通知证据说明',{exact:true}).fill('明确合成工程测试通知，非Qlib真实撤稿或修订声明；用于演示待核验→独立角色确认与影响链。');const change=await click('登记待核验来源变化','/research-items/'+row.item_id+'/source-changes',201);
   const beforeReview=await get('/research-items/'+row.item_id+'/lineage');expect(beforeReview.current_eligibility.eligible).toBe(true);
   await page.getByRole('button',{name:'退出登录',exact:true}).click();await page.getByPlaceholder('粘贴本地访问令牌').fill(tokens.owner);await page.getByRole('button',{name:'连接工作台',exact:true}).click();await page.goto(base+'/#library?id='+row.item_id);
   await page.getByRole('button',{name:proposal.id,exact:true}).click();await page.getByLabel('所有者独立决定理由',{exact:true}).fill('角色分离工程验收，仅研究使用，不认定两名自然人或盈利。');await click('所有者批准研究申请','/research-adoptions/'+proposal.id+'/decisions',201);
   await page.getByLabel('查看采用的冻结实验配置',{exact:true}).selectOption(proposal.id);await expect(page.getByText('采用时冻结配置、报告及当前资格',{exact:true})).toBeVisible();const frozen=await get('/research-adoptions/'+proposal.id+'/experiment-config');expect(frozen.comparison.id).toBe(fixture.comparison_id);
   await page.getByRole('button',{name:change.id,exact:true}).click();await page.getByLabel('来源变化独立复核理由',{exact:true}).fill('合成通知角色审核测试，确认本夹具必须重审；并非对Qlib公开事实的判断。');await click('所有者确认需重审','/source-changes/'+change.id+'/decisions',201);
   await page.reload();const afterChange=await get('/research-adoptions/'+proposal.id+'/experiment-config');expect(afterChange.current_eligibility.eligible).toBe(false);expect(afterChange.report.id).toBe(frozen.report.id);const blockedReproduce=await page.request.post(base+afterChange.reproduce_path,{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:{}});expect(blockedReproduce.status()).toBe(409);evidence.blocked_reproduce=await blockedReproduce.json();await page.getByLabel('查看采用的冻结实验配置',{exact:true}).selectOption(proposal.id);await expect(page.getByRole('button',{name:'显式重现该比较实验',exact:true})).toBeDisabled();
   const history=await get('/research-adoptions/'+proposal.id);expect(history.decisions.some(d=>d.decision==='APPROVE')).toBe(true);
   await page.getByRole('button',{name:change.id,exact:true}).click();await page.getByLabel('来源变化独立复核理由',{exact:true}).fill('保留已有批准历史；需要重新验证，不自动解除。');await page.getByLabel('专项复核对象类型',{exact:true}).selectOption('ADOPTION');await page.getByLabel('专项复核对象 ID',{exact:true}).fill(proposal.id);await click('保存对象专项复核记录','/source-changes/'+change.id+'/reviews',201);
   const impact=await get('/source-changes/'+change.id+'/impact');expect(impact.affected.adoptions).toContain(proposal.id);expect(impact.current_eligibility.eligible).toBe(false);
   Object.assign(evidence,{quote,card,link,proposal,change,frozen,afterChange,history,impact});flows.push('real-published-parse-manual-chinese-evidence-card-and-retrospective-link','researcher-request-owner-decision-frozen-real-config','unverified-notice-no-block-confirmed-impact-preserves-approval-and-requires-review');

  }
  const after=await get('/runtime-controls');expect(after.live_enabled).toBe(false);expect(after.stopped).toBe(before.stopped);expect(errors).toEqual([]);
  fs.writeFileSync(path.join(out,'cont24-research-journey-summary.json'),JSON.stringify({status:'PASS',scope:fixture?'SYNTHETIC_TRANSPORT_PREPARED_RESULTS':'DEFAULT_REMOTE_DISABLED',flows,evidence,page_errors:errors},null,2));console.log('PASS CONT24 research journey '+flows.length+' flow groups');
 }catch(e){await page.screenshot({path:path.join(out,'cont24-research-journey-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
