import { useState } from 'react';
import { api, ApiError, hasPendingWrite, items, TOKEN_KEY, useResource } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, ResourceState, Submit, useMutation } from './ui';
import { RawPreview } from './RawPreview';
import type { PreviewProfile } from './RawPreview';

type Pending = {path: string; body: Row};

export function RawData({references,onCreated}: {references: ReturnType<typeof useResource<Row>>; onCreated: (id: string) => void}) {
  const [previewProfile, setPreviewProfile] = useState<PreviewProfile>('project-daily-v1');
  const diagnosticOnly = previewProfile === 'baostock-daily-csv-v1';
  const [file,setFile] = useState<File | null>(null), [format,setFormat] = useState(''), [source,setSource] = useState(''), [license,setLicense] = useState(''), [synthetic,setSynthetic] = useState(''), [name,setName] = useState(''), [reference,setReference] = useState('');
  const [volume,setVolume] = useState(''), [lotSize,setLotSize] = useState(''), [amount,setAmount] = useState(''), [price,setPrice] = useState('');
  const [raw,setRaw] = useState<Row | null>(null), [pending,setPending] = useState<Pending | null>(null), [error,setError] = useState('');
  const {busy,run} = useMutation();
  async function write(path: string, body: Row) {
    try { const result = await api(path,'POST',body,path === '/data/raw-files' ? {preservePendingWrite:true} : undefined);setPending(null);return result; }
    catch (err) {if (err instanceof ApiError && err.idempotencyKey) setPending({path,body});throw err;}
  }
  async function submit() {
    setError('');
    try {
      if (diagnosticOnly) throw new Error('BaoStock 模式仅提供只读预检，不支持换算发布。');
      let original = raw;
      if (pending) {
        const result = await write(pending.path,pending.body);
        if (pending.path === '/data/normalization-runs') {onCreated(result.dataset_id);return result;}
        original=result;setRaw(result);
      }
      if (!original) {
        if (await hasPendingWrite('/data/raw-files')) throw new ApiError('已有原件上传结果尚未确认，请恢复原操作核对；禁止换正文或身份另建上传。',409,'PRIOR_RAW_UPLOAD_UNRESOLVED');
        if (!file) throw new Error('请选择原始 CSV 或 JSON 文件。');
        if (!format || !source || !license || !synthetic) throw new Error('请明确填写格式、来源、授权与数据性质。');
        const bytes = new Uint8Array(await file.arrayBuffer());
        let binary = '';for (let start=0;start<bytes.length;start+=32768) binary += String.fromCharCode(...bytes.subarray(start,start+32768));
        original = await write('/data/raw-files',{file_name:file.name,format,content_base64:btoa(binary),source,license,synthetic:synthetic === 'true'});
        setRaw(original);
      }
      if (!reference || !name || !volume || !amount || price !== 'CNY_PER_SHARE' || (volume === 'lots' && lotSize !== '100')) throw new Error('请明确选择参考版本及每项单位；按手计量时必须确认每手 100 股。');
      const result = await write('/data/normalization-runs',{raw_file_id:original.id,name,reference_version_id:reference,units:{volume,...(volume === 'lots' ? {shares_per_lot:100} : {}),amount,price},converter_version:'daily-units-v1'});
      onCreated(result.dataset_id);return result;
    } catch (err) {setError(err instanceof Error ? err.message : '操作失败');throw err;}
  }
  return <><RawPreview references={references} useDisabled={busy || Boolean(pending)} onProfileChange={setPreviewProfile} onUseOriginal={original => {if (diagnosticOnly || busy || pending) return; setRaw(original);setFormat(original.format);setSource(original.source);setLicense(original.license);setSynthetic(String(original.synthetic));setError('');}}/><Panel title="原始文件与单位换算" subtitle="保留原始字节，再按明确声明的单位发布日线快照">
    <Info warning>此路径要求绑定参考版本，所有单位由你明确声明。换算通过不代表来源或历史时点已经过外部核验。</Info>
    {diagnosticOnly && <Info warning>BaoStock CSV 只读预检已选择，下方换算发布已停用。格式通过不代表来源、用途或历史参考材料获准；不会创建真实会话或账本。</Info>}
    <form onSubmit={e => {e.preventDefault();void run(submit,'原始文件已保留，单位换算快照已发布。');}}>
      <fieldset disabled={diagnosticOnly || busy || Boolean(pending)}><legend>文件、来源与单位</legend>
        <fieldset disabled={Boolean(raw)}><legend>不可变原始文件</legend>
          <Field label="原始行情文件"><input required={!raw} type="file" accept=".csv,.json,text/csv,application/json" onChange={e => setFile(e.target.files?.[0] || null)}/></Field>
          <div className="form-grid">
            <Field label="原始文件格式"><select required value={format} onChange={e => setFormat(e.target.value)}><option value="">请选择格式</option><option value="csv">CSV</option><option value="json">JSON</option></select></Field>
            <Field label="原文件来源"><input required value={source} onChange={e => setSource(e.target.value)}/></Field>
            <Field label="原文件授权说明"><input required value={license} onChange={e => setLicense(e.target.value)}/></Field>
            <Field label="原文件数据性质"><select required value={synthetic} onChange={e => setSynthetic(e.target.value)}><option value="">请选择数据性质</option><option value="true">合成工程夹具</option><option value="false">授权导入 · 来源由导入者声明</option></select></Field>
          </div>
        </fieldset>
        <div className="form-grid">
          <Field label="换算快照名称"><input required value={name} onChange={e => setName(e.target.value)} maxLength={120}/></Field>
          <Field label="换算参考版本"><select required value={reference} onChange={e => setReference(e.target.value)}><option value="">请选择已有参考版本</option>{items(references.data).map(r => <option key={r.id} value={r.id}>{r.name} · {r.synthetic ? '合成' : '导入者声明'} · {r.source_version}</option>)}</select></Field>
          <Field label="原始成交量单位"><select required value={volume} onChange={e => {setVolume(e.target.value);setLotSize('');}}><option value="">请选择单位，不自动推断</option><option value="shares">股（shares）</option><option value="lots">手（lots）</option></select></Field>
          {volume === 'lots' && <Field label="确认原文件每手股数" hint="当前转换器仅支持明确声明的每手 100 股。"><select required value={lotSize} onChange={e => setLotSize(e.target.value)}><option value="">请核对来源后确认</option><option value="100">我确认：1 手 = 100 股</option></select></Field>}
          <Field label="原始成交额单位"><select required value={amount} onChange={e => setAmount(e.target.value)}><option value="">请选择单位，不自动推断</option><option value="CNY">人民币元（CNY）</option><option value="THOUSAND_CNY">千元（THOUSAND_CNY）</option></select></Field>
          <Field label="原始价格单位"><select required value={price} onChange={e => setPrice(e.target.value)}><option value="">请核对原文件后确认</option><option value="CNY_PER_SHARE">人民币元 / 股（CNY_PER_SHARE）</option></select></Field>
        </div>
      </fieldset>
      <ResourceState resource={references}/>
      {raw && <Info>原文件已不可变保存：{raw.id}。若换算失败，可修改单位或参考版本后重新提交；仍使用同一原文件。<JsonDetails title="原文件保留证据" value={raw}/></Info>}
      {error && <div role="alert"><Info warning>{error}</Info></div>}
      {pending && <Info warning>上次写入结果尚未确认，输入已锁定。下方重试只重发原请求并沿用原幂等键；请勿另建请求绕过待确认结果。</Info>}
      {diagnosticOnly ? <button type="button" disabled>仅预检，不支持换算发布</button> : <Submit busy={busy}>{pending ? '按原请求重试并查询结果' : raw ? '使用保留原文件重新换算' : '保存原文件并换算'}</Submit>}
      {raw && !pending && <button type="button" disabled={busy} className="button secondary" onClick={() => {setRaw(null);setError('');}}>另行导入文件（保留已存原件）</button>}
    </form>
  </Panel></>;
}

export function NormalizationEvidence({lineage}: {lineage: Row | null | undefined}) {
  const {busy,run} = useMutation(), [replay,setReplay] = useState<Row | null>(null);
  const identifier = lineage?.normalization_id || lineage?.id;
  const detail = useResource(identifier ? `/data/normalization-runs/${encodeURIComponent(identifier)}` : null);
  if (!lineage) return null;
  async function downloadOriginal() {
    const response = await fetch(`/api/v1/data/raw-files/${encodeURIComponent(lineage!.raw_file_id)}/content`,{headers:{Authorization:`Bearer ${sessionStorage.getItem(TOKEN_KEY) || ''}`},signal:AbortSignal.timeout(20000)});
    if (!response.ok) throw new Error(`原文件读取失败（${response.status}）；没有生成下载文件。`);
    const blob=await response.blob(), url=URL.createObjectURL(blob), anchor=document.createElement('a');
    anchor.href=url;anchor.download=lineage!.file_name || 'original-data.bin';anchor.click();setTimeout(() => URL.revokeObjectURL(url),1000);
  }
  return <div><h3 className="subheading">原始文件、单位换算与重放证据</h3><Info>重放核对原文件及标准行摘要，只验证转换可复现；不证明市场真实性或策略有效。</Info><JsonDetails title="快照换算血缘" value={lineage}/><ResourceState resource={detail}/>{detail.data && <JsonDetails title="转换运行记录" value={detail.data}/>}
    <div className="button-row">{identifier && <button className="button secondary" disabled={busy} onClick={() => void run(async () => {const result=await api(`/data/normalization-runs/${encodeURIComponent(identifier)}/replay`,'POST',{});setReplay(result);return result;},'重放核验结果已返回。')}>重放原始文件核验摘要</button>}{lineage.raw_file_id && <button className="button secondary" disabled={busy} onClick={() => void run(downloadOriginal,'原始字节下载已发起。')}>下载已保留原文件</button>}</div>{replay && <><Badge value={replay.status}/><JsonDetails title="本次重放结果" value={replay}/></>}
  </div>;
}
