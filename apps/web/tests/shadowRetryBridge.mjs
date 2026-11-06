// Transport bridge to the real TestClient API; no browser is created.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {apiModule,storage,harness,fill} from './shadowRetryHarness.mjs';
const lines=createInterface({input:process.stdin}),iterator=lines[Symbol.asyncIterator]();
const initial=JSON.parse((await iterator.next()).value),waiting=new Map();let sequence=0;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.token);
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{
 const seq=++sequence;waiting.set(seq,{resolve,reject});
 process.stdout.write(JSON.stringify({op:'request',seq,url,method:options.method,headers:options.headers,body:options.body})+'\n');
});
void(async()=>{for await(const line of iterator){const value=JSON.parse(line),request=waiting.get(value.seq);waiting.delete(value.seq);
 if(value.network_error)request.reject(Error('synthetic lost response'));
 else request.resolve(new Response(JSON.stringify(value.body),{status:value.status,headers:{'Content-Type':'application/json'}}));
}})();
let refreshes=0;const h=harness({runs:[initial.run],accountId:initial.run.account_id,strategy:initial.strategy,recordsReady:true,onActiveChange(){},onRefresh(){refreshes++;}},{timeoutMs:20000});
try{
 h.button('查看重试预览').props.onClick();await h.wait(()=>h.html().includes('确认批准这一次'));
 h.button('取消').props.onClick();assert.ok(!h.html().includes('确认批准'));
 h.button('查看重试预览').props.onClick();await h.wait(()=>h.html().includes('确认批准这一次'));
 assert.equal(h.find(n=>n.type==='input').props.checked,false);fill(h);
 const submit=h.find(n=>n.type==='form').props.onSubmit;submit({preventDefault(){}});submit({preventDefault(){}});
 const expected={success:'原合成日运行已完成一次重试',expired:'SHADOW_RETRY_EVIDENCE_CHANGED',denied:'FORBIDDEN',lost:'只读查询原日运行',bad_success:'只读查询原日运行'}[initial.scenario];
 await h.wait(()=>h.html().includes(expected));let html=h.html();
 if(['lost','bad_success'].includes(initial.scenario)){
  h.button('只读查询').props.onClick();await h.wait(()=>h.html().includes('原日记录显示已完成'));html+='\n'+h.html();
  h.button('关闭面板').props.onClick();h.button('查看重试预览').props.onClick();await h.wait(()=>h.html().includes('已有结果未知'));html+='\n'+h.html();
  assert.ok(!h.html().includes('确认批准'));
 }
 writeFileSync(initial.html,html);h.close();
 process.stdout.write(JSON.stringify({op:'done',scenario:initial.scenario,refreshes,request_count:sequence})+'\n');process.exit(0);
}catch(error){h.close();process.stderr.write(String(error.stack)+'\n');process.exit(1);}
