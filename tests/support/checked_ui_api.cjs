// No browser: actual component handlers + actual api.ts + loopback HTTP backend.
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict'),path=require('path');
const root=path.resolve(__dirname,'../..'),req=require('module').createRequire(process.env.CHECKED_UI_NODE_PACKAGE||path.join(root,'apps/web/package.json'));
const ts=req('typescript'),React=req('react'),crypto=require('crypto');
const cfg=JSON.parse(fs.readFileSync(0,'utf8')),slots=[],storage=new Map(),calls=[];let index=0,published=0,dropped=false;
const sessionStorage={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,String(v)),removeItem:k=>storage.delete(k)};
sessionStorage.setItem('ashare.session',cfg.token);
const modules={};
const base=new URL(cfg.base_url);assert.equal(base.hostname,'127.0.0.1');
const transport=async(url,options)=>{
 assert.ok(url.startsWith('/api/v1/'));calls.push({path:url,key:options.headers['Idempotency-Key'],body:options.body});
 const response=await fetch(new URL(url,base),options);
 if(!cfg.mode.startsWith('reject')&&!dropped&&response.ok&&url.endsWith('/checked-sample-imports')){dropped=true;await response.text();throw Error('injected lost successful response');}
 return response;
};
function load(name){if(modules[name])return modules[name].exports;const mod={exports:{}};modules[name]=mod;
 const code=ts.transpileModule(fs.readFileSync(path.join(root,'apps/web/src',name),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText;
 vm.runInNewContext(code,{module:mod,exports:mod.exports,require:n=>n==='react'?{...React,useState:v=>{const i=index++;if(!(i in slots))slots[i]=v;return [slots[i],x=>slots[i]=typeof x==='function'?x(slots[i]):x]}}:n==='./api'?load('api.ts'):n==='./checkedSample'?load('checkedSample.ts'):n==='./ui'?{Field:'Field',Info:'Info',Panel:'Panel',JsonDetails:'JsonDetails'}:req(n),TextEncoder,TextDecoder,Uint8Array,crypto:crypto.webcrypto,btoa,sessionStorage,fetch:transport,AbortSignal,setTimeout,clearTimeout});return mod.exports;
}
const component=load('CheckedSampleImport.tsx');
function render(){index=0;return component.CheckedSampleImport({onPublished:()=>published++});}
function all(n){return !n||typeof n!=='object'?[]:[n,...[n.props?.children].flat(Infinity).flatMap(all)];}
const find=(t,p)=>all(t).find(p);
async function idle(){for(let i=0;i<400;i++){await new Promise(r=>setTimeout(r,25));const t=render();if(!find(t,n=>n.props?.role==='status'))return t;}throw Error('UI timeout');}
(async()=>{
 let tree=render();const fields=all(tree).filter(n=>n.type==='input'&&n.props.type==='file');assert.equal(fields.length,4);
 fields.forEach((n,i)=>{const b=fs.readFileSync(cfg.files[i]);n.props.onChange({target:{files:[{size:b.length,arrayBuffer:async()=>b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)}]}});});
 find(tree,n=>n.props?.['aria-label']==='合成快照名称').props.onChange({target:{value:cfg.name}});tree=render();
 find(tree,n=>n.type==='input'&&n.props.type==='checkbox').props.onChange({target:{checked:true}});tree=render();
 find(tree,n=>n.type==='form').props.onSubmit({preventDefault(){}});assert.equal(find(render(),n=>n.type==='fieldset').props.disabled,true);tree=await idle();
 if(cfg.mode.startsWith('reject')){
  assert.equal(calls.length,1);assert.equal(published,0);assert.equal(find(tree,n=>n.type==='fieldset').props.disabled,false);assert.ok(find(tree,n=>n.props?.role==='alert'));assert.ok(!find(tree,n=>n.type?.name==='CheckedSampleResult'));
  const alert=find(tree,n=>n.props?.role==='alert').props.children;
  if(cfg.mode==='reject_then_fix'){
   const b=fs.readFileSync(cfg.corrected_declaration);all(tree).filter(n=>n.type==='input'&&n.props.type==='file')[3].props.onChange({target:{files:[{size:b.length,arrayBuffer:async()=>b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)}]}});
   tree=render();assert.equal(find(tree,n=>n.type==='input'&&n.props.type==='checkbox').props.checked,false);
   find(tree,n=>n.type==='input'&&n.props.type==='checkbox').props.onChange({target:{checked:true}});tree=render();find(tree,n=>n.type==='form').props.onSubmit({preventDefault(){}});tree=await idle();
   assert.equal(calls.length,2);assert.notEqual(calls[0].key,calls[1].key);assert.equal(published,1);assert.ok(find(tree,n=>n.type?.name==='CheckedSampleResult'));
  }
  console.log(JSON.stringify({rejected:true,alert,corrected_and_published:published===1}));return;
 }
 assert.equal(published,0);assert.equal(find(tree,n=>n.type==='fieldset').props.disabled,true);
 const retry=t=>find(t,n=>n.type==='button'&&n.props.children==='沿用原请求确认导入结果');assert.ok(retry(tree));
 if(cfg.mode==='identity'){
  sessionStorage.setItem('ashare.session',cfg.other_token);retry(tree).props.onClick();tree=await idle();
  assert.equal(calls.length,1,'changed identity must not submit pending import');assert.equal(find(tree,n=>n.type==='fieldset').props.disabled,true);
  sessionStorage.setItem('ashare.session',cfg.token);
 }
 retry(tree).props.onClick();tree=await idle();assert.equal(calls.length,2);assert.equal(calls[0].key,calls[1].key);assert.equal(calls[0].body,calls[1].body);assert.equal(published,1);
 const result=find(tree,n=>n.type?.name==='CheckedSampleResult');assert.ok(result);
 assert.ok(calls.every(x=>x.path==='/api/v1/data/checked-sample-imports'));
 console.log(JSON.stringify({value:result.props.value,requests:calls.length,same_key:true,same_body:true,identity_switch_blocked:cfg.mode==='identity',published_callbacks:published}));
})().catch(e=>{console.error(e.message);process.exitCode=1;});
