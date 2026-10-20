import type { Row } from './api';
export type ChangeDraft = {before: string; kind: 'DISPLAY'|'CALCULATION'|'DECISION'; title: string; feeBasis: string; family: string; source: string; reason: string};
export function changeBody(d: ChangeDraft): Row {
  const base={before_strategy_version_id:d.before,reason:d.reason};
  if(d.kind==='DISPLAY')return {...base,display_patch:{title:d.title}};
  if(d.kind==='CALCULATION')return {...base,report_fee_basis:d.feeBasis};
  return {...base,candidate:{family:d.family,source_id:d.source}};
}
export function publicationBody(body: Row, preview: {body:Row;value:Row}|null): Row {
  if(!preview||JSON.stringify(body)!==JSON.stringify(preview.body)||typeof preview.value.preview_sha256!=='string')throw Error('输入已改变或尚未预览，请重新核对变更。');
  return {...body,expected_preview_sha256:preview.value.preview_sha256};
}
export function changeVerificationBody(envelope: Row, expected: string): Row {
  if(!/^[a-f0-9]{64}$/.test(expected))throw Error('请输入独立保存的64位 SHA256。');
  return {snapshot:envelope.snapshot,expected_sha256:expected,...(envelope.canonical_snapshot_json===undefined?{}:{canonical_snapshot_json:envelope.canonical_snapshot_json})};
}
