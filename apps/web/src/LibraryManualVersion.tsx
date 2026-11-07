import { useEffect, useRef, useState } from 'react';
import { TOKEN_KEY } from './api';
import type { Row } from './api';
import { useLibraryWrite } from './libraryWrite';
import { localVersionBody, localPDFVersionBody, readLocalLibraryText } from './localLibraryText';
import { Field, Info, JsonDetails, Submit } from './ui';

export function LibraryManualVersion({itemId,sourceUrl,onCreated,pdf=false}:{itemId:string;sourceUrl:string;onCreated:()=>void;pdf?:boolean}){
 const [version,setVersion]=useState(''),[content,setContent]=useState(''),[license,setLicense]=useState(''),[basis,setBasis]=useState(''),[scope,setScope]=useState(''),[save,setSave]=useState(false),[parse,setParse]=useState(false);
 const [file,setFile]=useState<Row|null>(null),[reading,setReading]=useState(false),[error,setError]=useState(''),[last,setLast]=useState<Row|null>(null);
 const generation=useRef(0),revision=useRef(0),declaration=useRef({revision:-1,identity:'',save:false,parse:false}),alive=useRef(true),currentItem=useRef(itemId);currentItem.current=itemId;
 function invalidateDeclaration(){revision.current++;declaration.current={revision:-1,identity:'',save:false,parse:false};setSave(false);setParse(false);}
 function editDraft(){generation.current++;setReading(false);invalidateDeclaration();}
 function confirm(action:'save'|'parse',checked:boolean){const identity=sessionStorage.getItem(TOKEN_KEY)||'';if(declaration.current.identity!==identity||declaration.current.revision!==revision.current)declaration.current={identity,revision:revision.current,save:false,parse:false};declaration.current[action]=checked;setSave(declaration.current.save);setParse(declaration.current.parse);}
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;generation.current++;};},[]);
 const writer=useLibraryWrite((pdf?'local-pdf-version:':'local-version:')+itemId,()=>true,(_,value)=>{generation.current++;setReading(false);setLast(value);setContent('');setFile(null);invalidateDeclaration();onCreated();});
 const locked=writer.locked;
 async function choose(selected:File|undefined){
  const attempt=++generation.current,identity=sessionStorage.getItem(TOKEN_KEY)||'',originalItem=itemId;
  if(!selected){setReading(false);return;}if(locked)return;
  setReading(true);setError('');invalidateDeclaration();
  try{
   const value=await readLocalLibraryText(selected);
   if(!alive.current||attempt!==generation.current)return;
   if(originalItem!==currentItem.current||identity!==(sessionStorage.getItem(TOKEN_KEY)||'')){setError('资料或连接身份已变化，本次文件未带入草稿；请重新明确选择。');return;}
   invalidateDeclaration();setContent(value.content);setFile(value);
  }catch(e){if(alive.current&&attempt===generation.current)setError(e instanceof Error?e.message:'文件读取失败，请重新选择。');}
  finally{if(alive.current&&attempt===generation.current)setReading(false);}
 }
 return <details className="editor-details"><summary>{pdf?'登记本地授权 PDF 版本':'添加本地授权文本版本'}</summary>
 <Info warning>{pdf?'先登记此 PDF 的独立许可，不伪填正文；稍后在该版本上传文件。可读性校验本身也会提取文字，须同时获准保存与本地解析':'只保存你明确提交的文本到当前工作台'}，不访问来源链接，不下载、翻译或生成策略。许可范围由你声明，系统未独立核实或替你取得许可。摘要只能作为摘要证据。</Info>
 <p>沿用已登记来源：{sourceUrl}。没有真实来源地址时请先核对资料登记条件，勿编造链接。</p>
 <form onSubmit={e=>{e.preventDefault();if(locked||reading)return;try{if(!declaration.current.identity||declaration.current.identity!==(sessionStorage.getItem(TOKEN_KEY)||'')||declaration.current.revision!==revision.current){invalidateDeclaration();throw new Error('内容、许可范围或连接身份已变化，请重新核对当前文本并明确声明授权。');}const draft={version,content,license,basis,scope,save:declaration.current.save,parse:declaration.current.parse};const body=pdf?localPDFVersionBody(draft):localVersionBody(draft);setError('');writer.send({kind:'version',path:`/research-items/${itemId}/versions`,body});}catch(e){setError(e instanceof Error?e.message:'请核对输入。');}}}>
 <div className="form-grid"><Field label="版本标识" hint="明确输入；已保存内容不可覆盖。来源元数据占位版本可由后端核验后填充。"><input required disabled={locked} maxLength={100} value={version} onChange={e=>{editDraft();setVersion(e.target.value);}}/></Field>
 <Field label="材料范围"><select required disabled={locked} value={scope} onChange={e=>{editDraft();setScope(e.target.value);}}><option value="">明确选择本次材料</option><option value="ABSTRACT">摘要（非全文）</option><option value="FULLTEXT">全文</option></select></Field>
 <Field label="本版本许可" hint="填写实际许可或书面授权名称；自己的作品才可声明 SELF-AUTHORED。"><input required disabled={locked} maxLength={1000} value={license} onChange={e=>{editDraft();setLicense(e.target.value);}}/></Field></div>
 <Field label="许可依据与适用范围"><textarea required disabled={locked} maxLength={1600} value={basis} onChange={e=>{editDraft();setBasis(e.target.value);}} placeholder="说明授权人/许可条款、适用材料及本次允许的用途；不填写账户密钥。"/></Field>
 {!pdf&&<><Field label="选择本地授权文本" hint="仅 UTF-8 .txt / .md，最多 1 MiB；选择只填草稿，明确保存前不发送文件内容。"><input aria-label="选择本地授权文本" type="file" accept=".txt,.md,text/plain,text/markdown" disabled={locked} onChange={e=>{void choose(e.target.files?.[0]);e.target.value='';}}/></Field>
 {reading&&<Info>正在本地读取文本，尚未提交。<button type="button" onClick={()=>{generation.current++;setReading(false);}}>取消本次读取</button></Info>}
 {file&&<Info>已选 {file.name} · {file.size} 字节 · 原文本 SHA-256：{file.sha256}。UTF-8 BOM 如存在会原样保留；手工编辑后该文件摘要不再代表草稿。</Info>}
 <Field label="已授权原文" hint="可粘贴有权使用的摘要或正文；系统按最终提交文本计算 SHA-256。"><textarea required disabled={locked} rows={6} value={content} onChange={e=>{editDraft();setFile(null);setContent(e.target.value);}}/></Field></>}
 <label><input aria-label="确认有权本地保存" type="checkbox" checked={save} disabled={locked||reading} onChange={e=>confirm('save',e.target.checked)}/>我声明有权将当前{pdf?'PDF':'文本'}保存到本机工作台</label>
 <label><input aria-label="确认有权本地解析" type="checkbox" checked={parse} disabled={locked||reading} onChange={e=>confirm('parse',e.target.checked)}/>我的授权还允许本地段落解析、证据引用与研究评估</label>
 <Info>{pdf?'PDF 登记要求两项授权均明确；只有保存授权时不能在本入口上传 PDF。':'不勾选本地解析时仅保存文本，不能建立段落证据或全文检索。'}翻译、第三方处理、再分发在本次版本中均不授权；修改版本、材料范围、许可、依据或文本后须重新声明；切换身份也不能沿用原声明。后端仍独立检查范围。</Info>
 {error&&<Info warning>{error}</Info>}<Submit busy={locked||reading}>{pdf?'保存 PDF 许可声明':'保存不可变版本'}</Submit></form>
 {writer.pending&&<Info warning>保存结果未知，保留原身份、资料和声明；请先查询版本，再明确核对。<button disabled={writer.busy} onClick={writer.retry}>沿用原请求确认版本保存</button></Info>}
 {last&&<><Info>版本已返回：{last.version} · {last.sha256||'尚未接收 PDF 原件'}。{pdf&&'请展开该版本，明确选择并导入 PDF，再创建解析任务；不会自动上传或排队。'}许可声明未经核验；请在“从原文建立可追溯证据”及人工评审中继续检查，未批准技术采用。</Info><JsonDetails title="本次本地版本与限定许可" value={last}/></>}
 </details>;
}
