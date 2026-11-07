import test from 'node:test';
import assert from 'node:assert/strict';
import {panel,storage,nodes,apiModule,ui} from './libraryPanelHarness.mjs';
import {governance} from './libraryGovernanceHarness.mjs';
globalThis.sessionStorage=storage();
const proof={id:'ev_pdf',item_id:'ri_pdf',version_id:'rv_pdf',parse_id:'dp_pdf',anchor:'page:1:paragraph:1',quote:'Self-authored: costs need evidence.',claim:'自编材料不证明策略有效。'};
const record={id:'review',gates:{},scoring:{version:'research_priority_v1.2',classification:'BLOCKED_GATES',hard_gates_passed:false,p_min:8,p_max:88,coverage:.2,scores:{relevance:2},missing_reasons:{method:'没有方法实验依据'}}};
async function exercise(fn,review=record){
 const old=[apiModule.useResource,globalThis.fetch],calls=[],notices=[],refreshes=[];
 sessionStorage.setItem(apiModule.TOKEN_KEY,'guidance-test-user');
 const detail={id:'ri_pdf',review_version:1,reviews:[review],evidence:[proof],achieved_evidence_levels:['E0']};
 apiModule.useResource=path=>({data:path==='/research-items/ri_pdf'?detail:{items:[]},loading:false,error:null,refresh(){refreshes.push(path);}});
 globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'review-created',scoring:record.scoring,adoption_approved:false}),{status:201});};
 const h=panel(governance.LibraryGovernance,{itemId:'ri_pdf',versions:[{id:'rv_pdf',version:'self-authored-v1'}]},notices);
 try{await fn({h,calls,notices,detail,refreshes});}finally{h.close();[apiModule.useResource,globalThis.fetch]=old;}
}
test('blocked review exposes every missing gate and concrete next step',()=>exercise(async({h})=>{
 const html=h.html();for(const label of ['资料身份与版本','材料许可与用途','数据来源与可得时点','代码与执行隔离','固定评价与比较'])assert.ok(html.includes(label),'missing guidance: '+label);
 assert.ok(html.includes('未提供 / 未知'));assert.ok(html.includes('本评分表不提交门禁确认'));assert.ok(html.includes('不会自动解锁'));assert.ok(html.includes('没有方法实验依据'));
}));
test('existing PDF evidence can be explicitly selected without copying ID',()=>exercise(async({h,calls})=>{
 const check=h.find(n=>n.props['aria-label']==='评分引用证据 ev_pdf');assert.equal(check.props.checked,false);
 assert.ok(h.html().includes(proof.quote));assert.ok(h.html().includes(proof.anchor));check.props.onChange({target:{checked:true}});
 const field=nodes(h.find(n=>n.type===ui.Field&&n.props.label==='评分引用证据 ID')).find(n=>n.type==='input');assert.equal(field.props.value,proof.id);assert.equal(calls.length,0);
}));
test('mixed saved gates distinguish true, false and unknown without certifying permission',()=>exercise(async({h})=>{
 const html=h.html();for(const text of ['记录为满足（未独立核验）','记录为不满足','未提供 / 未知','不是当前授权或系统独立核验结果'])assert.ok(html.includes(text));
},{...record,gates:{identity:true,rights:false,data:null,isolation:'true'}}));
test('contradictory historical gate fields cannot silently override BLOCKED_GATES',()=>exercise(async({h})=>{
 assert.ok(h.html().includes('门禁字段与阻塞状态不一致'));assert.ok(h.html().includes('本页不重算或覆盖后端结论'));
},{...record,gates:{identity:true,rights:true,data:true,isolation:true,evaluation:true}}));
test('no current evidence and changed item do not invent choices',()=>exercise(async({h,detail})=>{
 detail.evidence=[];assert.ok(h.html().includes('当前没有可选的原文证据'));
 detail.evidence=[proof];h.draw({itemId:'another-item',versions:[]});assert.ok(!nodes(h.draw()).some(n=>n.props['aria-label']==='评分引用证据 ev_pdf'));
}));
test('duplicate selection, cancellation and readonly refresh preserve explicit draft',()=>exercise(async({h,calls,refreshes})=>{
 const input=()=>nodes(h.find(n=>n.type===ui.Field&&n.props.label==='评分引用证据 ID')).find(n=>n.type==='input');
 input().props.onChange({target:{value:'manual-id'}});
 for(let i=0;i<2;i++)h.find(n=>n.props['aria-label']==='评分引用证据 ev_pdf').props.onChange({target:{checked:true}});
 assert.equal(input().props.value,'manual-id ev_pdf');h.button('刷新可选原文证据').props.onClick();assert.equal(input().props.value,'manual-id ev_pdf');assert.deepEqual(refreshes,['/research-items/ri_pdf']);
 h.find(n=>n.props['aria-label']==='评分引用证据 ev_pdf').props.onChange({target:{checked:false}});assert.equal(input().props.value,'manual-id');assert.equal(calls.length,0);
}));
test('ineligible translation is visibly blocked and can be removed from the draft',()=>exercise(async({h,detail,calls})=>{
 detail.evidence=[{...proof,translation_edition_id:'old-edition',current_eligibility:{eligible:false,reasons:[{code:'WITHDRAWN'}]}}];
 let checkbox=h.find(n=>n.props['aria-label']==='评分引用证据 ev_pdf');assert.equal(checkbox.props.disabled,true);checkbox.props.onChange({target:{checked:true}});
 const input=()=>nodes(h.find(n=>n.type===ui.Field&&n.props.label==='评分引用证据 ID')).find(n=>n.type==='input');assert.equal(input().props.value,'');assert.ok(h.html().includes('当前引用需复核'));assert.ok(h.html().includes('WITHDRAWN'));
 input().props.onChange({target:{value:'ev_pdf'}});checkbox=h.find(n=>n.props['aria-label']==='评分引用证据 ev_pdf');assert.equal(checkbox.props.disabled,false);checkbox.props.onChange({target:{checked:false}});assert.equal(input().props.value,'');assert.equal(calls.length,0);
}));
test('choosing evidence leaves submitted gates empty and scores uninferred',()=>exercise(async({h,calls})=>{
 h.find(n=>n.props['aria-label']==='评分引用证据 ev_pdf').props.onChange({target:{checked:true}});
 h.find(n=>n.type==='form').props.onSubmit({preventDefault(){}});await h.wait(()=>calls.length===1);
 const body=JSON.parse(calls[0].body);assert.deepEqual(body.gates,{});assert.deepEqual(body.evidence,['ev_pdf']);assert.ok(Object.values(body.scores).every(v=>v===null));assert.equal(body.decision,'NEEDS_EVIDENCE');
}));
