export const LOCAL_TEXT_BYTES=1024*1024;
export function validateLocalText(content:string){
 if(!content.trim())throw new Error('文本为空，请选择或粘贴有权使用的摘要或原文。');
 if(new TextEncoder().encode(content).byteLength>LOCAL_TEXT_BYTES)throw new Error('本地文本最多 1 MiB；请提供范围明确的小型文本版本。');
 if(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/.test(content)||content.startsWith('%PDF-'))throw new Error('仅接受有效纯文本；PDF、二进制或异常字符不能作为文本导入。');
 for(const c of content){const n=c.codePointAt(0)!;if(n>=0xD800&&n<=0xDFFF)throw new Error('文本含异常 Unicode 字符，请修正后提交。');}
}
export async function readLocalLibraryText(file:Pick<File,'name'|'size'|'arrayBuffer'>){
 if(!/\.(txt|md)$/i.test(file.name))throw new Error('本入口只支持 UTF-8 .txt / .md；PDF 请使用版本中的授权 PDF 入口，Word 需在有权转换时另行准备文本。');
 if(file.size<=0||file.size>LOCAL_TEXT_BYTES)throw new Error('文件必须非空且不超过 1 MiB。');
 const bytes=await file.arrayBuffer();if(bytes.byteLength!==file.size)throw new Error('读取字节数与所选文件不符，请重新选择。');
 let content:string;try{content=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes);}catch{throw new Error('文件不是有效 UTF-8；请明确转换编码后重新选择，系统不猜测或替换字符。');}
 validateLocalText(content);
 const sha256=[...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(v=>v.toString(16).padStart(2,'0')).join('');
 return {content,name:file.name,sha256,size:bytes.byteLength};
}
export function localVersionBody(input:{version:string;content:string;license:string;basis:string;scope:string;save:boolean;parse:boolean}){
 validateLocalText(input.content);
 return declaredVersionBody(input);
}
function declaredVersionBody(input:Parameters<typeof localVersionBody>[0]){
 if(!input.version.trim())throw new Error('请明确填写本次版本标识；不能覆盖已保存版本。');
 if(!input.save||!input.license.trim()||/^(unknown|未知|待核实|未授权)$/i.test(input.license.trim())||!input.basis.trim())throw new Error('请明确许可名称、依据，并确认有权在本机保存；未知许可不能保存原文。');
 if(!['ABSTRACT','FULLTEXT'].includes(input.scope))throw new Error('请明确选择摘要或全文，不能把摘要当作已取得全文。');
 const rights_evidence=`用户声明；材料范围：${input.scope==='ABSTRACT'?'摘要（非全文）':'全文'}。本次仅保存用户提供文本${input.parse?'及本地解析':'，未授权本地解析'}；不授权翻译、第三方处理或再分发。依据：${input.basis.trim()}`;
 if(rights_evidence.length>2000)throw new Error('许可依据过长，请缩短至 1600 字以内。');
 return {version:input.version.trim(),content:input.content,license:input.license.trim(),rights:{save_metadata:'ALLOW',download:'ALLOW',local_parse:input.parse?'ALLOW':'DENY',translate:'DENY',third_party:'DENY',redistribute:'DENY'},rights_evidence};
}
export function localPDFVersionBody(input:Parameters<typeof localVersionBody>[0]){
 if(!input.parse)throw new Error('PDF 可读性检查也会提取正文；必须明确有权本地解析，否则不能提交。');
 const body=declaredVersionBody(input);
 return {...body,content:'',content_type:'application/pdf',rights_evidence:body.rights_evidence.replace('用户提供文本','用户提供 PDF')};
}
