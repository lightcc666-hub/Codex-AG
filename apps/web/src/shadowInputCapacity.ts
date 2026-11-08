import type {Row} from './api';

// Read-only, versioned accounting. Missing or inconsistent totals never imply space.
export function verifiedInputCapacity(c:Row|null|undefined):Row|null {
 const numeric=['max_bindings','used_bindings','remaining_bindings','pending_first_attempts','unallocated_bindings','plan_binding_shortfall','max_content_bytes','used_content_bytes','remaining_content_bytes','blob_content_bytes','binding_content_bytes'];
 const valid=c?.schema_version==='shadow-input-capacity-v1'&&c.scope==='WHOLE_RUNTIME_DATABASE'&&['ABSENT','PRESENT'].includes(c.archive_schema)
  &&numeric.every(k=>Number.isSafeInteger(c[k])&&c[k]>=0)&&c.max_bindings>0&&c.max_content_bytes>0
  &&c.remaining_bindings===Math.max(0,c.max_bindings-c.used_bindings)&&c.unallocated_bindings===Math.max(0,c.remaining_bindings-c.pending_first_attempts)
  &&c.plan_binding_shortfall===Math.max(0,c.used_bindings+c.pending_first_attempts-c.max_bindings)
  &&c.used_content_bytes===c.blob_content_bytes+c.binding_content_bytes&&c.remaining_content_bytes===Math.max(0,c.max_content_bytes-c.used_content_bytes)
  &&c.future_content_bytes===null&&c.sixty_sessions_verified===false&&c.real_forward_days===0&&c.live_enabled===false;
 const shared=c?.shared_primary,v2=shared?.packed_v2,u=shared?.unique_v1;
 const v3=shared?.schema_version==='shadow-primary-capacity-v3';
 const uniqueValid=v3?Boolean(u?.contract==='FROZEN_UNIQUE_V1'&&['ABSENT','PRESENT'].includes(u.archive_schema)
  &&['used_bindings','pending_first_attempts','charged_content_bytes','stored_content_bytes','document_bytes','retry_binding_bytes','reserved_receipt_bytes','stored_receipt_bytes','committed_runs'].every(k=>Number.isSafeInteger(u[k])&&u[k]>=0)
  &&u.charged_content_bytes===u.document_bytes+u.retry_binding_bytes+u.reserved_receipt_bytes
  &&u.stored_content_bytes===u.document_bytes+u.retry_binding_bytes+u.stored_receipt_bytes
  &&u.stored_receipt_bytes<=u.reserved_receipt_bytes&&u.committed_runs<=u.used_bindings
  &&u.single_document_bytes===2097152&&u.real_forward_days===0):u===undefined;
 const sharedValid=shared===undefined||(c!=null&&uniqueValid&&(v3?shared.scope==='WHOLE_RUNTIME_DATABASE_ALL_PRIMARY':shared?.schema_version==='shadow-primary-capacity-v2'&&shared.scope==='WHOLE_RUNTIME_DATABASE_V1_AND_V2_PRIMARY')
  &&['max_bindings','used_bindings','pending_first_attempts','remaining_bindings','unallocated_bindings','plan_binding_shortfall','max_content_bytes','charged_content_bytes','remaining_content_bytes'].every(k=>Number.isSafeInteger(shared[k])&&shared[k]>=0)
  &&shared.max_bindings>0&&shared.max_bindings<=c.max_bindings&&shared.max_content_bytes>0&&shared.max_content_bytes<=c.max_content_bytes
  &&v2?.contract==='FROZEN_PACKED_V2'&&['ABSENT','PRESENT'].includes(v2.archive_schema)
  &&['used_bindings','pending_first_attempts','charged_content_bytes','stored_content_bytes','blocks_bytes','recipes_bytes','envelopes_bytes','reserved_receipt_bytes','stored_receipt_bytes'].every(k=>Number.isSafeInteger(v2[k])&&v2[k]>=0)
  &&v2.charged_content_bytes===v2.blocks_bytes+v2.recipes_bytes+v2.envelopes_bytes+v2.reserved_receipt_bytes
  &&v2.stored_content_bytes===v2.blocks_bytes+v2.recipes_bytes+v2.envelopes_bytes+v2.stored_receipt_bytes&&v2.stored_receipt_bytes<=v2.reserved_receipt_bytes
  &&shared.v1?.used_bindings===c.used_bindings&&shared.v1?.used_content_bytes===c.used_content_bytes&&shared.v1?.pending_first_attempts===c.pending_first_attempts
  &&shared.used_bindings===c.used_bindings+v2.used_bindings+(v3?u.used_bindings:0)&&shared.pending_first_attempts===c.pending_first_attempts+v2.pending_first_attempts+(v3?u.pending_first_attempts:0)
  &&shared.charged_content_bytes===c.used_content_bytes+v2.charged_content_bytes+(v3?u.charged_content_bytes:0)
  &&shared.remaining_bindings===Math.max(0,shared.max_bindings-shared.used_bindings)
  &&shared.unallocated_bindings===Math.max(0,shared.remaining_bindings-shared.pending_first_attempts)
  &&shared.plan_binding_shortfall===Math.max(0,shared.used_bindings+shared.pending_first_attempts-shared.max_bindings)
  &&shared.remaining_content_bytes===Math.max(0,shared.max_content_bytes-shared.charged_content_bytes)
  &&shared.real_forward_days===0&&shared.live_enabled===false&&v2.real_forward_days===0);
 return valid&&sharedValid?{base:c,shared,quota:shared||c,packed:v2,unique:u}:null;
}
