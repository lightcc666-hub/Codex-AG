"""No browser: execute actual TSX handlers using isolated hook and network doubles."""
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=r'''
const fs=require('fs'),ts=require('./node_modules/typescript'),Module=require('module'),assert=require('assert/strict');
let slots=[],index=0,token='first',calls=[],pending=true;
const link={id:'link',comparison_id:'cmp',comparison_manifest_sha256:'sha',integration_card_id:'card',strategy_version:'strategy'};
let detail={id:'cmp',content_sha256:'sha',reassessment:{new_runs_allowed:true}};
global.sessionStorage={getItem:()=>token};
class ApiError extends Error{constructor(){super('unknown');this.idempotencyKey='original-key';}}
const react={useState:v=>{const i=index++;if(!(i in slots))slots[i]=v;return [slots[i],v=>slots[i]=typeof v==='function'?v(slots[i]):v];},useEffect:()=>{}};
const api={TOKEN_KEY:'ashare.session',ApiError,api:async()=>{calls.push(token);if(pending)throw new ApiError();return{id:'job'};},useResource:path=>({data:path?.endsWith('/report')?null:detail,refresh:()=>{},error:null})};
const ui=new Proxy({useMutation:()=>({busy:false,run:async f=>{try{await f();}catch{}}})},{get:(t,k)=>k in t?t[k]:'div'});
let source=fs.readFileSync('src/LibraryCandidateRun.tsx','utf8').replace('function CandidateExecution(','export function CandidateExecution(');
const code=ts.transpileModule(source,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText;
const mod=new Module(process.cwd()+'/independent-candidate.cjs');mod.filename=process.cwd()+'/independent-candidate.cjs';mod.paths=module.paths;
mod.require=name=>name==='react'?react:name==='./api'?api:name==='./ui'?ui:name==='./ComparisonResearch'?{ComparisonReport:()=>null}:require(name);
mod._compile(code,mod.filename);
function render(){index=0;return mod.exports.CandidateExecution({link,disabled:false,onReview:()=>{},onLock:()=>{}});}
function buttons(v,out=[]){if(!v||typeof v!=='object')return out;if(v.type==='button')out.push(v);const c=v.props?.children;for(const x of Array.isArray(c)?c:[c]){if(Array.isArray(x))x.forEach(y=>buttons(y,out));else buttons(x,out);}return out;}
(async()=>{const first=buttons(render())[0];assert.equal(first.props.disabled,false);first.props.onClick();await new Promise(r=>setImmediate(r));token='second';const retry=buttons(render()).find(b=>String(b.props.children).includes('沿用原请求'));assert.ok(retry);retry.props.onClick();await new Promise(r=>setImmediate(r));assert.equal(calls.length,1,'identity changed: unknown original must not create another request');token='first';pending=false;buttons(render()).find(b=>String(b.props.children).includes('沿用原请求')).props.onClick();await new Promise(r=>setImmediate(r));assert.equal(calls.length,2);console.log('identity-switch refusal and original-identity retry passed');})().catch(e=>{console.error(e);process.exitCode=1;});
'''

def test_pending_retry_never_switches_authenticated_identity():
    result=subprocess.run(['node','-e',SCRIPT],cwd=ROOT/'apps/web',capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr


def test_mismatching_frozen_detail_never_enables_execution():
    prefix=SCRIPT.split('(async()=>')[0]
    assertion="detail.content_sha256='other';assert.equal(buttons(render())[0].props.disabled,true);assert.equal(calls.length,0);detail.content_sha256='sha';detail.id='other';assert.equal(buttons(render())[0].props.disabled,true);assert.equal(calls.length,0);"
    result=subprocess.run(['node','-e',prefix+assertion],cwd=ROOT/'apps/web',capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr


def test_matching_report_only_prefills_on_explicit_click():
    prefix=SCRIPT.split('(async()=>')[0]
    assertion="let reviews=[];const props={link,disabled:false,onReview:v=>reviews.push(v)};let tree=mod.exports.CandidateResult({...props,report:{comparison_id:'other',manifest_hash:'sha'}});assert.equal(buttons(tree)[0].props.disabled,true);buttons(tree)[0].props.onClick();assert.equal(reviews.length,0);tree=mod.exports.CandidateResult({...props,report:{comparison_id:'cmp',manifest_hash:'wrong'}});assert.equal(buttons(tree)[0].props.disabled,true);tree=mod.exports.CandidateResult({...props,report:{comparison_id:'cmp',manifest_hash:'sha'}});assert.equal(reviews.length,0);buttons(tree)[0].props.onClick();assert.deepEqual(reviews,[link]);assert.equal(calls.length,0);"
    result=subprocess.run(['node','-e',prefix+assertion],cwd=ROOT/'apps/web',capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr
