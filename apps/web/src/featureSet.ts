import type { Row } from './api';

// Preserve the legacy payload exactly when no FeatureSet is selected.
export function modelFeatureBody(legacy: Row, version: string): Row {
  if (!version) return legacy;
  const {factors: _f, lookback: _l, configuration_version_id: _c, research_view_id: _v, ...base} = legacy;
  return {...base, feature_set_version_id: version};
}
export function featurePublication(body: Row, preview: Row | null, key: string): Row {
  if (JSON.stringify(body) !== key || !preview || preview.inputKey !== key || typeof preview.value?.preview_sha256 !== 'string')
    throw Error('输入已改变或尚未预览，请重新核对后发布。');
  return {...body, preview_sha256: preview.value.preview_sha256};
}
