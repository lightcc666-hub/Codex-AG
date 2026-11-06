import {Field, Info, JsonDetails} from './ui';
import type {Row} from './api';
export const emptyLicenseDraft = {title:'', source_reference:'', declared_holder:'', declared_uses:'', text:''};
export function licenseEvidencePacket(draft: typeof emptyLicenseDraft, confirmed: boolean) {
  if (Object.values(draft).every(value => !value.trim())) return undefined;
  if (!Object.values(draft).every(value => value.trim())) throw new Error('请完整填写待审核许可材料，或清空全部材料字段。');
  if (!confirmed) throw new Error('请声明有权将该材料保存在本地用于审核；这不表示行情使用已获授权。');
  if (new TextEncoder().encode(draft.text).length > 65536) throw new Error('许可文本最多 64 KiB UTF-8。');
  return {...draft, retention_assertion:'USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW'};
}
export function SourceLicenseEvidenceForm({draft, confirmed, onChange, onConfirm}: {
  draft: typeof emptyLicenseDraft; confirmed: boolean;
  onChange: (value: typeof emptyLicenseDraft) => void; onConfirm: (value: boolean) => void;
}) {
  const labels = {title:'材料标题', source_reference:'材料来源引用', declared_holder:'声明的授权主体', declared_uses:'声明的用途与限制', text:'许可原文或明确标注的摘录'};
  return <details><summary>附上待审核许可材料（可选）</summary>
    <Info warning>材料仅供人工审核，系统不验证其真实性或完整性，不授予数据许可，不增加真实观察天数。本工作台可读来源的 owner、researcher、viewer 角色均可查看原文，不是个人私有材料。请勿填写密码、令牌或无关个人资料。来源引用只保存文本，不会联网打开。</Info>
    {Object.entries(labels).map(([key,label]) => <Field key={key} label={label}>
      <textarea aria-label={label} value={draft[key as keyof typeof draft]} rows={key === 'text' ? 6 : 2}
        onChange={e => {onChange({...draft,[key]:e.target.value}); onConfirm(false);}}/>
    </Field>)}
    <label><input type="checkbox" checked={confirmed} onChange={e => onConfirm(e.target.checked)}/>我声明有权将这些材料保存在本地用于人工审核；不是行情使用授权确认。</label>
    <p>材料随不可变来源版本保存；更正需登记新版本，不能覆盖旧材料。</p>
  </details>;
}
export function SourceLicenseEvidenceView({source}: {source: Row}) {
  const packet = source.spec?.license_evidence;
  if (!packet) return <Info warning>该来源尚未附上许可审核材料；许可声明不等于授权。</Info>;
  return <><Info warning>许可材料已登记，尚未审核。数据使用授权未确认；真实观察仍关闭，观察天数增量为 0。</Info>
    <JsonDetails title="待审核许可材料及原文摘要（非授权凭据）" value={{materials:packet,receipt:source.license_evidence_receipt}}/></>;
}
