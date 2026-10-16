import { useState } from 'react';
import { api, download, items, useResource } from './api';
import type { Row } from './api';
import { Badge, dateTime, Field, Info, JsonDetails, Panel, ResourceState, RowLink, Submit, Table, useMutation } from './ui';

export function ReferenceProvenance({reference}: {reference: Row | null | undefined}) {
  if (!reference) return <Info warning>未绑定证券主数据与交易日历版本；证券身份、节假日与历史状态未经版本核验。</Info>;
  return <><div className="detail-meta"><Badge value={reference.synthetic ? '合成参考数据' : '导入者声明来源'} tone="amber"/><Badge value="未经外部核验" tone="amber"/><span>来源：{reference.source || '未登记'}</span><span>来源版本：{reference.source_version || '未登记'}</span></div><Info warning>参考版本校验只证明文件符合契约。来源真实性、历史完整性与时点证据仍需独立核验；不代表真实供应商已接通。</Info><JsonDetails title="参考版本与来源证据" value={reference}/></>;
}

export function ReferenceData({resource, onCreated}: {resource: ReturnType<typeof useResource<Row>>; onCreated: (id: string) => void}) {
  const [open,setOpen] = useState(false), [raw,setRaw] = useState(''), [filename,setFilename] = useState(''), [selected,setSelected] = useState('');
  const {busy,run} = useMutation();
  const detail = useResource(selected ? `/data/reference-versions/${encodeURIComponent(selected)}` : null);
  return <Panel title="证券主数据与交易日历版本" subtitle="先登记不可变参考版本，再绑定日线快照" action={<button className="button secondary compact" onClick={() => setOpen(x => !x)}>导入参考版本</button>}>
    <Info>合成夹具与授权导入分开标记。所有参考版本均保留来源声明；当前没有外部供应商真实性核验。</Info>
    {open && <form onSubmit={e => {e.preventDefault();void run(async () => {
      if (!raw.trim()) throw new Error('请选择或粘贴已授权的参考版本 JSON。');
      const body: unknown = JSON.parse(raw);
      if (!body || Array.isArray(body) || typeof body !== 'object') throw new Error('参考版本必须为包含 instruments 和 calendar 的 JSON 对象。');
      const result = await api('/data/reference-versions','POST',body);
      resource.refresh();setSelected(result.id);onCreated(result.id);setOpen(false);return result;
    },'参考版本已保存。来源声明尚未经外部核验。');}}>
      <Field label="已授权参考版本 JSON 文件" hint="仅读取所选文件；后端校验证券、逐日日历、时区与覆盖范围。"><input type="file" accept=".json,application/json" disabled={busy} onChange={e => {const file = e.target.files?.[0];if (file) void run(async () => {setRaw('');setFilename(file.name);setRaw(await file.text());return file.name;},'文件已读取，尚未提交。');}}/></Field>
      <Field label={filename ? `参考版本内容 · ${filename}` : '或粘贴参考版本 JSON'}><textarea required rows={10} value={raw} onChange={e => setRaw(e.target.value)} spellCheck={false}/></Field>
      <details className="editor-details"><summary>查看合成契约示例</summary><p className="muted-note">示例仅供工程验证。证券使用独立永久标识 ins_demo；覆盖期内每个自然日必须分别列出 SH 与 SZ，含休市日。时间明确标记 +08:00，业务时区为 Asia/Shanghai。</p><pre className="original-text">{JSON.stringify(referenceExample,null,2)}</pre><button type="button" className="button secondary compact" onClick={() => download('synthetic-reference-template.json',JSON.stringify(referenceExample,null,2))}>下载合成参考示例</button></details>
      <Submit busy={busy}>校验并保存参考版本</Submit>
    </form>}
    <ResourceState resource={resource}/>
    <Table headers={['名称 / ID','来源 / 版本','性质','覆盖日期','证券 / 日历条数','创建时间']} rows={items(resource.data).map(r => [<RowLink onClick={() => setSelected(r.id)}><span>{r.name}<small>{r.id}</small></span></RowLink>,<span>{r.source}<small>{r.source_version}</small></span>,<Badge value={r.synthetic ? '合成 · 未经外部核验' : '导入者声明 · 未经外部核验'} tone="amber"/>,`${r.coverage_start} — ${r.coverage_end}`,`${r.instrument_count} / ${r.calendar_count}`,dateTime(r.created_at)])} empty="尚未登记参考版本"/>
    {selected && <div><h3 className="subheading">参考版本详情</h3><ResourceState resource={detail}/>{detail.data && <ReferenceProvenance reference={detail.data}/>}</div>}
  </Panel>;
}

const referenceExample = {
  name: '合成参考契约示例', source: '本地合成夹具', source_version: 'fixture-v1', synthetic: true,
  license: 'SELF-AUTHORED', provenance: 'synthetic_fixture', source_document: '本地生成，仅验证数据契约',
  coverage_start: '2025-01-02', coverage_end: '2025-01-03',
  instruments: [{
    instrument_id:'ins_demo',exchange:'SH',local_code:'600000',security_type:'STOCK',board:'MAINBOARD',currency:'CNY',listed_at:'2000-01-01',delisted_at:null,
    name_history:[{name:'合成示例证券',effective_from:'2000-01-01',effective_to:null,available_at:'2025-01-01T08:00:00+08:00'}],
    status_history:[{status:'TRADING',effective_from:'2000-01-01',effective_to:null,available_at:'2025-01-01T08:00:00+08:00'}],
  }],
  calendar: ['2025-01-02','2025-01-03'].flatMap(date => ['SH','SZ'].map(exchange => ({exchange,date,is_open:true,available_at:'2025-01-01T08:00:00+08:00',reason:'合成工作日，仅工程测试'}))),
};
