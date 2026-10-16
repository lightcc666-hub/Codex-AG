import type { Row } from './api';
export function walkForwardSelectionReady(selected:string,detail:Row|null,busy:boolean,pending:boolean,loading:boolean,error:unknown){
 return Boolean(selected)&&!busy&&!pending&&!loading&&!error&&detail?.id===selected;
}
export function WalkForwardSelection({selected,detailId,ready}:{selected:string;detailId?:string;ready:boolean}){
 return <section aria-label="当前滚动计划操作身份"><p>当前选中计划：<strong data-testid="walkforward-selected-plan" data-ready={String(ready)} data-detail-id={detailId||''}>{selected||'尚未选择'}</strong></p><p>{ready?'已核对相同身份的最新详情，可明确操作。':'等待写入确认或所选计划详情；操作暂不可用。'}</p></section>;
}
