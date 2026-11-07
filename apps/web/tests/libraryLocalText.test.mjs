import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import {panel,storage,nodes,apiModule,ui} from './libraryPanelHarness.mjs';
const require=createRequire(import.meta.url),text=require('../node_modules/.cache/library-governance-ui/localLibraryText.js'),view=require('../node_modules/.cache/library-governance-ui/LibraryManualVersion.js');
const input={version:'manual-v1',content:'自编摘要。',license:'自编示例的限定许可',basis:'仅本机保存和研究，非真实第三方授权。',scope:'ABSTRACT',save:true,parse:true};
test('explicit local rights never inherit broader known-license actions',()=>{
 for(const parse of [true,false]){const body=text.localVersionBody({...input,license:'SELF-AUTHORED',parse});assert.equal(body.rights.local_parse,parse?'ALLOW':'DENY');for(const action of ['translate','third_party','redistribute'])assert.equal(body.rights[action],'DENY');assert.ok(body.rights_evidence.includes('摘要（非全文）'));}
});
for(const changed of [{save:false},{license:'UNKNOWN'},{basis:'   '},{scope:''},{version:''},{content:'  '},{content:'bad\uD800'}])test('invalid declaration is rejected '+JSON.stringify(changed),()=>assert.throws(()=>text.localVersionBody({...input,...changed})));
test('UTF-8 BOM and Chinese bytes preserve source digest',async()=>{const bytes=new TextEncoder().encode('\uFEFF自编材料\r\n第二行'),r=await text.readLocalLibraryText(new File([bytes],'中文 摘要.txt'));assert.equal(r.content,'\uFEFF自编材料\r\n第二行');assert.equal(r.sha256,createHash('sha256').update(bytes).digest('hex'));});
for(const [name,bytes] of [['paper.pdf','text'],['empty.txt',''],['invalid.txt',new Uint8Array([0xFF,0xFE,0x00])],['binary.md','a\0b'],['renamed.txt','%PDF-1.7'],['big.txt','x'.repeat(text.LOCAL_TEXT_BYTES+1)]])test('file rejected '+name,async()=>assert.rejects(text.readLocalLibraryText(new File([bytes],name))));
test('declared file size mismatch is rejected',async()=>assert.rejects(text.readLocalLibraryText({name:'a.txt',size:1,arrayBuffer:async()=>new TextEncoder().encode('two').buffer})));

globalThis.sessionStorage=storage();let count=0;
async function exercise(fn){
 const previous=globalThis.fetch,notices=[],calls=[];let created=0;sessionStorage.setItem(apiModule.TOKEN_KEY,'local-test-identity');
 globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'saved',version:'manual-v1',sha256:'s'}),{status:201});};
 const h=panel(view.LibraryManualVersion,{itemId:'local-'+(++count),sourceUrl:'https://example.com/self-authored',onCreated:()=>created++},notices);
 const field=label=>nodes(h.find(n=>n.type===ui.Field&&n.props.label===label)).find(n=>['input','textarea','select'].includes(n.type));
 const set=(label,value)=>field(label).props.onChange({target:{value}}),confirm=()=>{h.find(n=>n.props['aria-label']==='确认有权本地保存').props.onChange({target:{checked:true}});h.find(n=>n.props['aria-label']==='确认有权本地解析').props.onChange({target:{checked:true}});};
 const choose=file=>h.find(n=>n.props['aria-label']==='选择本地授权文本').props.onChange({target:{files:file?[file]:[],value:''}});
 for(const [label,value] of [['版本标识',input.version],['本版本许可',input.license],['材料范围',input.scope],['许可依据与适用范围',input.basis],['已授权原文',input.content]])set(label,value);
 const submit=()=>h.find(n=>n.type==='form').props.onSubmit({preventDefault(){}});
 try{await fn({h,field,set,confirm,choose,submit,notices,calls,created:()=>created});}finally{h.close();globalThis.fetch=previous;}
}
function delayed(content){let resolve;return {file:{name:'delayed.txt',size:new TextEncoder().encode(content).length,arrayBuffer:()=>new Promise(r=>{resolve=r;})},release:()=>resolve(new TextEncoder().encode(content).buffer)};}
for(const [label,value] of [['版本标识','other-v2'],['材料范围','FULLTEXT'],['本版本许可','Different declared license'],['许可依据与适用范围','new permission basis'],['已授权原文','new text']])test('editing resets declaration: '+label,()=>exercise(async({h,set,confirm,submit,calls})=>{confirm();set(label,value);assert.equal(h.find(n=>n.props['aria-label']==='确认有权本地保存').props.checked,false);submit();await new Promise(r=>setTimeout(r,15));assert.equal(calls.length,0);}));
test('identity switch cannot carry authorization checkbox into new submit',()=>exercise(async({h,confirm,submit,calls})=>{confirm();sessionStorage.setItem(apiModule.TOKEN_KEY,'different-identity');submit();await new Promise(r=>setTimeout(r,15));assert.equal(calls.length,0);assert.ok(h.html().includes('重新核对'));confirm();submit();await h.wait(()=>calls.length===1);assert.equal(calls[0].headers.Authorization,'Bearer different-identity');}));
test('normal explicitly confirmed text submits once with limited permissions',()=>exercise(async({confirm,submit,h,calls,created})=>{confirm();submit();submit();await h.wait(()=>created()===1);assert.equal(calls.length,1);const body=JSON.parse(calls[0].body);assert.equal(body.content,input.content);assert.equal(body.rights.third_party,'DENY');}));
test('selecting text only fills a draft, cancels prior declarations and sends no API call',()=>exercise(async({choose,h,field,confirm,calls})=>{confirm();choose(new File(['selected local text'],'note.md'));await h.wait(()=>field('已授权原文').props.value==='selected local text');assert.equal(calls.length,0);assert.equal(h.find(n=>n.props['aria-label']==='确认有权本地保存').props.checked,false);}));
for(const mode of ['new_file','edit_text','edit_scope','cancel','identity','unmount'])test('late read cannot replace newer draft: '+mode,()=>exercise(async({h,choose,set,field,calls})=>{
 const old=delayed('old read');choose(old.file);
 if(mode==='new_file'){choose(new File(['new read'],'new.txt'));await h.wait(()=>field('已授权原文').props.value==='new read');}
 if(mode==='edit_text')set('已授权原文','manual newest text');
 if(mode==='edit_scope')set('材料范围','FULLTEXT');
 if(mode==='cancel')h.button('取消本次读取').props.onClick();
 if(mode==='identity')sessionStorage.setItem(apiModule.TOKEN_KEY,'changed-during-read');
 if(mode==='unmount')h.close();
 old.release();await new Promise(r=>setTimeout(r,25));assert.notEqual(field('已授权原文').props.value,'old read');assert.equal(calls.length,0);
}));
test('cancelled file picker preserves current text',()=>exercise(async({choose,field,calls})=>{choose(undefined);assert.equal(field('已授权原文').props.value,input.content);assert.equal(calls.length,0);}));
