export type SampleFile = {size:number; arrayBuffer():Promise<ArrayBuffer>};
export type SampleSelection = {sample:SampleFile; reference:SampleFile; license:SampleFile; declaration:SampleFile};
const caps={sample:5*1024*1024,reference:4*1024*1024,license:1024*1024,declaration:65536};
const names={sample:'行情样本',reference:'参考日历',license:'许可说明',declaration:'样本声明'};
function base64(bytes:Uint8Array){let value='';for(let i=0;i<bytes.length;i+=32768)value+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(value);}
async function sha(bytes:Uint8Array){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');}
// JSON.parse validates syntax, while this second pass preserves duplicate-key
// evidence (including escaped names) instead of accepting last-key-wins.
export function strictDeclarationJson(text:string){
 const result=JSON.parse(text);let i=0;
 const ws=()=>{while(i<text.length&&/\s/.test(text[i]))i++;};
 const string=()=>{const start=i++;while(i<text.length){if(text[i]==='\\'){i+=2;continue;}if(text[i++]==='"')return JSON.parse(text.slice(start,i));}throw new Error('声明字符串未结束');};
 function value(depth:number){
  if(depth>128)throw new Error('样本声明嵌套过深');ws();
  if(text[i]==='{'){
   i++;ws();const seen=new Set<string>();if(text[i]==='}'){i++;return;}
   while(true){ws();const key=string();if(seen.has(key))throw new Error('样本声明含重复字段，请移除歧义后再提交');seen.add(key);ws();i++;value(depth+1);ws();if(text[i++]==='}')return;}
  }
  if(text[i]==='['){i++;ws();if(text[i]===']'){i++;return;}while(true){value(depth+1);ws();if(text[i++]===']')return;}}
  if(text[i]==='"'){string();return;}
  while(i<text.length&&!/[\s,}\]]/.test(text[i]))i++;
 }
 value(0);return result;
}
export async function checkedSampleRequest(name:string, files:SampleSelection, confirmed:boolean){
 if(!confirmed)throw new Error('请明确确认自有合成数据的研究使用声明。');
 if(!name.trim()||name.trim().length>120)throw new Error('快照名称须为1至120个字符。');
 const bytes={} as Record<keyof SampleSelection,Uint8Array>;
 for(const key of Object.keys(caps) as Array<keyof SampleSelection>){
  const file=files[key];if(!file||file.size<=0||file.size>caps[key])throw new Error(`${names[key]}缺失、为空或超过大小限制。`);
  bytes[key]=new Uint8Array(await file.arrayBuffer());
  if(bytes[key].length!==file.size)throw new Error(`${names[key]}读取不完整，请重新选择。`);
 }
 let declaration;
 try{declaration=strictDeclarationJson(new TextDecoder('utf-8',{fatal:true}).decode(bytes.declaration));}catch(e){throw new Error('样本声明必须是无重复字段的 UTF-8 JSON：'+(e instanceof Error?e.message:'解析失败'));}
 if(!declaration||declaration.synthetic!==true||declaration.permission_assertion!=='SELF_AUTHORED_SYNTHETIC'||declaration.permission_scope!=='OFFLINE_SAMPLE_CHECK')throw new Error('这里只接收自有合成样本的离线检查声明，不能导入真实行情。');
 if(typeof declaration.source_id!=='string'||!declaration.source_id.trim())throw new Error('样本声明缺少来源。');
 if(!['csv','json'].includes(declaration.format))throw new Error('样本格式须在声明中明确为 csv 或 json。');
 for(const [key,field] of [['sample','sample_sha256'],['reference','reference_sha256'],['license','license_evidence_sha256']] as const){
  if(await sha(bytes[key])!==declaration[field])throw new Error(`${names[key]}与声明中的摘要不一致；请核对原文件，系统不会自动改写摘要。`);
 }
 const body={name:name.trim(),sample_base64:base64(bytes.sample),reference_base64:base64(bytes.reference),license_evidence_base64:base64(bytes.license),declaration,research_permission:'SELF_AUTHORED_SYNTHETIC_RESEARCH'};
 if(new TextEncoder().encode(JSON.stringify(body)).length>10*1024*1024)throw new Error('编码后的总请求超过10 MiB，请缩小样本。');
 return body;
}
