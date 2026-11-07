import { useCallback, useEffect, useState } from 'react';
export type Row = Record<string, any>;
export const TOKEN_KEY = 'ashare.session';
const PENDING_KEY = 'ashare.pending-writes';
function readPending(): [string,string][] { try {return JSON.parse(sessionStorage.getItem(PENDING_KEY) || '[]');} catch {return [];} }
const pending = new Map<string, string>(readPending());
function savePending() { sessionStorage.setItem(PENDING_KEY,JSON.stringify([...pending.entries()])); }
// Signing out revokes browser access but must not discard unresolved writes.
export function endSession() {sessionStorage.removeItem(TOKEN_KEY);}
// Read the existing uncertainty registry without clearing or transferring keys.
// A domain UI may offer queries only while an earlier command is unresolved.
export async function hasPendingWrite(path:string,method='POST'):Promise<boolean> {
  // Another identity's unresolved command for this same resource must not be
  // replaced. This exposes no body/key and never replays that identity's request.
  const prefix=`${method}:${path}:`;
  return [...pending.keys()].some(key=>key.replace(/^v2:[a-f0-9]{64}:/,'').startsWith(prefix));
}
async function sha256(value: string) {return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value))),b=>b.toString(16).padStart(2,'0')).join('');}
export type VersionConflict = {resource_type: string; current_version: number; submitted_version: number | null; fields: Array<{field: string; latest_value: string | number | boolean | null}>};
export type ErrorMetadata = {
  conflict?: VersionConflict;
  request_id?: string; retryable?: boolean; retry_after_seconds?: number;
  details?: Array<{field: string; message: string; code?: string}>;
  task_id?: string; resource_scope?: string; next_action?: string;
};
export class ApiError extends Error implements ErrorMetadata {
  conflict?: VersionConflict;
  request_id?: string; retryable?: boolean; retry_after_seconds?: number;
  details?: ErrorMetadata['details']; task_id?: string; resource_scope?: string; next_action?: string;
  constructor(message: string, public status: number, public code = '', public idempotencyKey?: string, metadata: ErrorMetadata = {}) {
    super(message);this.name='ApiError';Object.assign(this,metadata);
  }
}
function safeMetadata(detail: Row, outer: Row): ErrorMetadata {
  const text = (value: unknown) => typeof value === 'string' && value.length > 0 ? value.slice(0,1000) : undefined;
  const details = Array.isArray(detail.details) ? detail.details.filter((item: unknown): item is Row => Boolean(item) && typeof item === 'object' && typeof (item as Row).field === 'string' && typeof (item as Row).message === 'string').slice(0,50).map(item => ({field:item.field.slice(0,200),message:item.message.slice(0,1000),...(text(item.code) ? {code:text(item.code)} : {})})) : undefined;
  const value=detail.conflict;
  const conflict: VersionConflict | undefined = value && typeof value === 'object' && typeof value.resource_type === 'string' && Number.isSafeInteger(value.current_version) && value.current_version >= 0 && (value.submitted_version === null || (Number.isSafeInteger(value.submitted_version) && value.submitted_version >= 0)) && Array.isArray(value.fields) ? {
    resource_type:value.resource_type.slice(0,200),current_version:value.current_version,submitted_version:value.submitted_version,
    fields:value.fields.filter((item: Row) => item && typeof item.field === 'string' && (item.latest_value === null || ['string','number','boolean'].includes(typeof item.latest_value))).slice(0,50).map((item: Row) => ({field:item.field.slice(0,200),latest_value:typeof item.latest_value === 'string' ? item.latest_value.slice(0,1000) : item.latest_value}))
  } : undefined;
  return {conflict,request_id:text(detail.request_id) || text(outer.request_id),retryable:typeof detail.retryable === 'boolean' ? detail.retryable : undefined,
    retry_after_seconds:Number.isSafeInteger(detail.retry_after_seconds) && detail.retry_after_seconds >= 0 ? detail.retry_after_seconds : undefined,
    details,task_id:text(detail.task_id),resource_scope:text(detail.resource_scope),next_action:text(detail.next_action)};
}
export function errorDescription(error: unknown): string {
  if (!(error instanceof Error)) return '操作未完成，请查看服务状态。';
  if (!(error instanceof ApiError)) return error.message;
  const lines=[error.message];
  if (error.code) lines.push(`错误代码：${error.code}`);
  if (error.request_id) lines.push(`服务请求 ID：${error.request_id}`);
  if (error.resource_scope) lines.push(`受影响范围：${error.resource_scope}`);
  if (error.task_id) lines.push(`关联任务：${error.task_id}`);
  if (error.retryable !== undefined) lines.push(error.retryable ? '允许在确认状态后重试。' : '请先处理原因，不要直接重复提交。');
  if (error.retry_after_seconds !== undefined) lines.push(`至少等待 ${error.retry_after_seconds} 秒后再按指引操作。`);
  if (error.next_action) lines.push(`下一步：${error.next_action}`);
  else lines.push(error.status === 401 ? '下一步：重新连接工作台后继续；已有记录不受影响。' : error.status === 403 ? '下一步：使用有权访问的身份；其他已授权操作可以继续。' : error.idempotencyKey ? '下一步：先查询业务结果；重试须保留原请求与幂等键。' : '下一步：核对输入或刷新相关资源；其他可用页面可以继续使用。');
  if (error.conflict) {
    lines.push(`版本冲突：${error.conflict.resource_type} 当前版本 ${error.conflict.current_version}，提交版本 ${error.conflict.submitted_version ?? '未提供'}。`);
    for (const field of error.conflict.fields) lines.push(`最新 ${field.field}：${String(field.latest_value ?? '空值')}`);
    lines.push('请先明确重新读取最新内容，核对差异后手动重新填写并提交；不会自动合并或重发草稿。');
  }
  for (const item of error.details || []) lines.push(`${item.field}：${item.message}${item.code ? `（${item.code}）` : ''}`);
  return lines.join('\n');
}
export function uncertainCode(code:string):boolean {return /UNKNOWN|UNCERTAIN|IDEMPOTENCY_CONFLICT/.test(code)||code==='SHADOW_COMPUTE_OUTCOME_UNRESOLVED';}
export async function api<T = Row>(path: string, method = 'GET', body?: unknown, options?:{validateResponse?:(value:T)=>boolean;preservePendingWrite?:boolean}): Promise<T> {
  const token = sessionStorage.getItem(TOKEN_KEY) || '';
  const headers: Record<string,string> = {Authorization: `Bearer ${token}`};
  const serialized = body === undefined ? undefined : JSON.stringify(body);
  const previousSignature = `${method}:${path}:${serialized}`;
  const [hash,identity] = method === 'GET' ? ['', ''] : await Promise.all([sha256(previousSignature),sha256(token)]);
  const signature = `v2:${identity}:${method}:${path}:${hash}`;
  let reusingPending = false;
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json';
    // These library panels may unmount while a write is unresolved. Keep the
    // existing registry authoritative; never infer new identity/body on remount.
    if(options?.preservePendingWrite&&!pending.has(signature)){
      for(const [prior,key] of pending)if(prior!==signature&&prior.replace(/^v2:[a-f0-9]{64}:/,'').startsWith(`${method}:${path}:`)){
        throw new ApiError(`此入口仍有原写入待核对：${key}。请先查询原记录；仅恢复原身份及完整原请求可确认，不能更换身份或正文另建请求。`,409,'ORIGINAL_WRITE_REQUIRED');
      }
    }
    // Legacy versions did not record identity. Never transfer such a key to a
    // possibly different caller or silently discard it to create a new write.
    const legacyKey = pending.get(`${method}:${path}:${hash}`) || pending.get(previousSignature);
    if (legacyKey) throw new ApiError(`发现旧版未确认请求，无法核验原身份，已暂停自动重试。请查询关联业务记录并核对请求标识：${legacyKey}。退出或更换身份不会删除该记录。`,409,'LEGACY_REQUEST_OUTCOME_UNKNOWN',legacyKey);
    let key = pending.get(signature);
    reusingPending = Boolean(key);
    if (!key) { key = crypto.randomUUID(); pending.set(signature, key); savePending(); }
    headers['Idempotency-Key'] = key;
  }
  let response: Response;
  try { response = await fetch(`/api/v1${path}`, {method, headers, body: serialized, signal: AbortSignal.timeout(20000)}); }
  catch { const key = headers['Idempotency-Key']; throw new ApiError(`服务连接失败或请求超时。${key ? `写入结果尚未确认，请查询关联记录；重试沿用原键。请求标识：${key}` : '请重试读取服务状态。'}`, 0, 'CONNECTION_ERROR', key); }
  let data: Row;
  try { data = await response.json(); if (data === null || typeof data !== 'object') throw new Error('Invalid response'); }
  catch { const key = headers['Idempotency-Key']; throw new ApiError(`服务返回内容无法解析，操作结果尚未确认。${key ? `请查询关联记录；重试保留原键。请求标识：${key}` : '请重试读取。'}`,response.status,'RESPONSE_OUTCOME_UNKNOWN',key); }
  if (!response.ok) {
    const detail = data.error ?? data.detail ?? data;
    const record: Row = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : {};
    const code = typeof record.code === 'string' ? record.code : '';
    // Losing authorization on a retry cannot settle an earlier unknown write.
    const uncertain = response.status >= 500 || uncertainCode(code)
      || (reusingPending && [401,403].includes(response.status));
    if (!uncertain) {pending.delete(signature);savePending();}
    let message = typeof detail === 'string' ? detail : typeof record.message === 'string' ? record.message : undefined;
    // Compatibility for legacy validation arrays; never display submitted input or arbitrary objects.
    if (Array.isArray(detail)) message = detail.filter(x => x && typeof x.msg === 'string').map((x: Row) => `${Array.isArray(x.loc) ? x.loc.slice(1).filter((v: unknown) => typeof v === 'string' || typeof v === 'number').join('.') : '参数'}: ${x.msg}`).join('；');
    const metadata=safeMetadata(record,data);
    const key = uncertain ? headers['Idempotency-Key'] : undefined;
    const fallback = response.status === 401 ? '访问令牌无效或已失效，请重新登录。' : response.status === 403 ? '当前身份无权执行此操作。' : `请求失败（${response.status}）`;
    throw new ApiError(`${message || fallback}${key ? ` 幂等请求标识：${key}；请查询关联业务记录，重试不会换键。` : ''}`, response.status, code, key,metadata);
  }
  if(options?.validateResponse){
    let valid=false;try{valid=options.validateResponse(data as T);}catch{valid=false;}
    if(!valid)throw new ApiError('服务响应未通过原业务对象核验，结果尚未确认。请只查询原记录，不要换键重新提交。',response.status,'RESPONSE_OUTCOME_UNKNOWN',headers['Idempotency-Key']);
  }
  pending.delete(signature);savePending();
  return data as T;
}
export function useResource<T = Row>(path: string | null, interval = 0) {
  const [data, setData] = useState<T | null>(null), [error, setError] = useState<ApiError | null>(null), [loading, setLoading] = useState(false), [updated, setUpdated] = useState<Date | null>(null), [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision(x => x + 1), []);
  useEffect(() => { setData(null); setError(null); setUpdated(null); }, [path]);
  useEffect(() => {
    if (!path) return;
    let active = true, timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      if (active) setLoading(true);
      try { const result = await api<T>(path); if (active) { setData(result); setError(null); setUpdated(new Date()); } }
      catch (err) { if (active) setError(err as ApiError); }
      finally { if (active) { setLoading(false); if (interval) timer = setTimeout(load, interval); } }
    };
    void load(); return () => { active = false; clearTimeout(timer); };
  }, [path, interval, revision]);
  return {data, error, loading, updated, refresh};
}
export const items = (value: Row | null | undefined): Row[] => value?.items ?? [];
export function download(name: string, content: string, type = 'application/json') {
  const url = URL.createObjectURL(new Blob([content], {type})), anchor = document.createElement('a');
  anchor.href = url; anchor.download = name; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function parseCsv(text: string): Row[] {
  const rows: string[][] = []; let row: string[] = [], value = '', quoted = false;
  for (let i = 0; i < text.length; i++) { const char = text[i]; if (char === '"') { if (quoted && text[i + 1] === '"') { value += '"'; i++; } else quoted = !quoted; } else if (!quoted && (char === ',' || char === '\n' || char === '\r')) { row.push(value); value = ''; if (char !== ',') { if (row.some(x => x)) rows.push(row); row = []; if (char === '\r' && text[i + 1] === '\n') i++; } } else value += char; }
  if (quoted) throw new Error('CSV 引号未闭合。'); row.push(value); if (row.some(x => x)) rows.push(row);
  const header = rows.shift()?.map(x => x.replace(/^\uFEFF/, '').trim()); if (!header?.length) throw new Error('CSV 缺少表头。');
  return rows.map((r, index) => { if (r.length !== header.length) throw new Error(`CSV 第 ${index + 2} 行列数不一致。`); return Object.fromEntries(header.map((h, i) => [h, h === 'volume' ? Number(r[i]) : r[i]])); });
}
