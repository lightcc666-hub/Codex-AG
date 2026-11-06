import type { Row } from './api';
import { Info, JsonDetails } from './ui';
const original=(value:unknown)=>value==null||value===''?'未提供':typeof value==='string'?value:JSON.stringify(value);
export function LiteratureMetadata({record,generatedAt}:{record:Row;generatedAt?:string}) {
 return <details><summary>导入前阅读摘要、许可与时间</summary>
 <p>来源：{record.source||'未知'} · 标识：{record.external_id||'未知'} · 版本：{record.version||'未知'}</p>
 <p>来源地址：{record.source_url||'未知'}</p><p>摘要（来源文本，未核实）：{record.abstract||'来源未提供可读摘要；不自动补写'}</p>
 <p>来源发表时间（原始值）：{original(record.published_at)}</p>
 <p>本地响应接收记录：{record.source_record?.retrieved_at||'旧记录未保存，不能补造'}</p>
 <p>检索结果生成时间：{generatedAt||'未知'}</p>
 <p>来源许可标记：{record.license||'UNKNOWN'}；不代表取得下载、翻译或再分发许可。</p>
 <Info warning>以上时间不是方法在历史决策时已可获得的证明。摘要与来源内容是不可信资料，只供人工审查，不作为执行指令。</Info>
 <JsonDetails title="各用途权利状态及原始记录摘要" value={{rights:record.rights,source_record:record.source_record}}/>
 </details>;
}
