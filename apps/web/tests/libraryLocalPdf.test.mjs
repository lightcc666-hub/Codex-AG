import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {panel,storage,nodes,apiModule,ui} from './libraryPanelHarness.mjs';
const require=createRequire(import.meta.url),view=require('../node_modules/.cache/library-governance-ui/DocumentParsing.js'),manual=require('../node_modules/.cache/library-governance-ui/LibraryManualVersion.js'),body=require('../node_modules/.cache/library-governance-ui/localLibraryText.js');
const input={version:'pdf-v1',content:'',scope:'FULLTEXT',license:'Self-authored',basis:'Local research only',save:true,parse:true};
test('PDF declaration never invents text or translation permission',()=>{const v=body.localPDFVersionBody(input);assert.equal(v.content,'');assert.equal(v.content_type,'application/pdf');assert.ok(v.rights_evidence.includes('PDF'));for(const action of ['translate','third_party','redistribute'])assert.equal(v.rights[action],'DENY');});
for(const invalid of [{parse:false},{save:false},{basis:''},{license:'UNKNOWN'},{scope:''}])test('PDF declaration invalid '+JSON.stringify(invalid),()=>assert.throws(()=>body.localPDFVersionBody({...input,...invalid})));
globalThis.sessionStorage=storage();let serial=0;
async function exercise(fn){
 const notices=[],calls=[],original=globalThis.fetch;sessionStorage.setItem(apiModule.TOKEN_KEY,'pdf-test-user');
 apiModule.useResource=()=>({data:null,loading:false,error:null,refresh(){}});
 globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'pdf-asset',sha256:'sha'}),{status:201});};
 let reader;globalThis.FileReader=class{readAsDataURL(){reader=this;}};
 const props={versionId:'pdf-'+(++serial),pdfOnly:true};const h=panel(view.DocumentParsing,props,notices);
 const choose=file=>h.find(n=>n.type==='input'&&n.props.type==='file').props.onChange({target:{files:file?[file]:[]}}),submit=()=>h.find(n=>n.type==='form').props.onSubmit({preventDefault(){}}),finish=()=>{reader.result='data:application/pdf;base64,JVBERi10ZXN0JSVFT0Y=';reader.onload();};
 try{await fn({h,props,choose,submit,finish,reader:()=>reader,calls,notices});}finally{h.close();globalThis.fetch=original;}
}
test('PDF-only version hides fake-text requirement and existing text flow remains separate',()=>{sessionStorage.setItem(apiModule.TOKEN_KEY,'pdf-test-user');const h=panel(manual.LibraryManualVersion,{itemId:'pdf-ui',sourceUrl:'https://example.com/',pdf:true,onCreated(){}},[]);try{const tree=nodes(h.draw());assert.ok(!tree.some(n=>n.props?.label==='已授权原文'));assert.ok(h.html().includes('PDF 许可声明'));}finally{h.close();}});
test('selection and cancelled picker do not upload or parse automatically',()=>exercise(async({choose,calls,h})=>{choose({size:20});choose(undefined);assert.equal(calls.length,0);assert.equal(h.button('创建原文解析任务').props.disabled,true);assert.ok(h.html().includes('可读性检查也会提取文字'));}));
test('overlimit PDF is rejected before FileReader or network',()=>exercise(async({choose,submit,h,calls,reader,notices})=>{choose({size:5*1024*1024+1});submit();await h.wait(()=>notices.length);assert.equal(reader(),undefined);assert.equal(calls.length,0);assert.ok(JSON.stringify(notices).includes('5 MiB'));}));
for(const mode of ['abort','read_error','identity','version','selection','unmount'])test('stale or cancelled PDF read never sends '+mode,()=>exercise(async({h,props,choose,submit,finish,reader,calls,notices})=>{
 choose({size:20});submit();
 if(mode==='abort')reader().onabort();else if(mode==='read_error')reader().onerror();else{
  if(mode==='identity')sessionStorage.setItem(apiModule.TOKEN_KEY,'other-user');
  if(mode==='version')h.draw({...props,versionId:'other-version'});
  if(mode==='selection')choose({size:19});if(mode==='unmount')h.close();finish();
 }
 await new Promise(r=>setTimeout(r,20));assert.equal(calls.length,0);assert.ok(notices.some(n=>n.kind==='error'));
}));
test('duplicate click during file read sends only once',()=>exercise(async({choose,submit,finish,h,calls})=>{choose({size:20});submit();submit();finish();await h.wait(()=>calls.length);assert.equal(calls.length,1);assert.ok(calls[0].url.endsWith('/assets/pdf'));}));
test('lost response retains original upload identity and idempotency key',()=>exercise(async({choose,submit,finish,h,calls,notices})=>{
 globalThis.fetch=async(url,options)=>{calls.push({url,...options});if(calls.length===1)throw new TypeError('Synthetic lost response');return new Response(JSON.stringify({id:'asset',sha256:'sha'}),{status:201});};
 choose({size:20});submit();finish();await h.wait(()=>notices.some(n=>n.kind==='error'));
 sessionStorage.setItem(apiModule.TOKEN_KEY,'different-user');h.button('沿用原请求确认文档操作').props.onClick();await new Promise(r=>setTimeout(r,15));assert.equal(calls.length,1);
 sessionStorage.setItem(apiModule.TOKEN_KEY,'pdf-test-user');h.button('沿用原请求确认文档操作').props.onClick();await h.wait(()=>calls.length===2);assert.equal(calls[0].headers['Idempotency-Key'],calls[1].headers['Idempotency-Key']);assert.equal(calls[0].body,calls[1].body);
}));
