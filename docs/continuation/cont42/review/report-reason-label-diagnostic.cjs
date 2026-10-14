const {chromium}=require('../../../../apps/web/node_modules/@playwright/test');
const fs=require('fs');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'/usr/bin/chromium',args:['--no-sandbox']});
 try{
 const page=await browser.newPage();
 await page.setContent('<label><span>绑定报告政策理由</span><textarea>合成开发期三周期固定口径验收</textarea></label>');
 const before=await page.getByLabel('绑定报告政策理由',{exact:true}).count();
 const source=fs.readFileSync('apps/web/src/ResearchReports.tsx','utf8');
 if(!source.includes('<textarea aria-label="绑定报告政策理由"'))throw Error('Product missing explicit stable label');
 await page.locator('textarea').evaluate(el=>el.setAttribute('aria-label','绑定报告政策理由'));
 const after=await page.getByLabel('绑定报告政策理由',{exact:true}).count();
 await page.getByLabel('绑定报告政策理由',{exact:true}).fill('禁用新月报保留不可变历史');
 if(before!==0||after!==1)throw Error('Label regression not reproduced/fixed');
 console.log(JSON.stringify({status:'PASS',scope:'isolated static DOM only, no application service',before_exact_label_matches:before,after_exact_label_matches:after,second_edit:await page.locator('textarea').inputValue(),root_cause:'Nested label text includes populated textarea text for getByLabel exact lookup; explicit aria-label stable across edits'}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
