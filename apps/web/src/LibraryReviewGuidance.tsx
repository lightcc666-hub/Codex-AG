import type { Row } from './api';
import { Info, Table } from './ui';

const gates=[
 ['identity','资料身份与版本','核对来源链接、实际原文版本及原件 SHA；来源冲突可在“资料身份、来源冲突与重解析追溯”查看，不能凭标题相同认定同一论文。'],
 ['rights','材料许可与用途','核对实际许可条款或授权依据及本次用途，保留在对应版本记录。用户声明不等于系统取得或核实版权，保存、解析、翻译、再分发须分别核对。'],
 ['data','数据来源与可得时点','补充论文数据来源、用途许可、历史证券池及特征和标签的可得时点；暂无法证明的内容在证据与评分缺失原因中明确记录。'],
 ['isolation','代码与执行隔离','先核查代码、额外依赖和可验证的隔离条件；仅使用已有可信组件，不因论文导入或评审通过就执行附带代码。'],
 ['evaluation','固定评价与比较','需要实际实现、固定数据/时间切分、基准、成本和预算。已有模型或组合实现可沿“版本化技术接入卡”及候选固定比较继续，保留失败和未知结果，再走人工采用审查。'],
] as const;

/** Explain the recorded review only; never infer or mutate eligibility. */
export function LibraryReviewGuidance({review}:{review:Row}){
 const blocked=review.scoring?.classification==='BLOCKED_GATES',recordedPass=gates.every(([key])=>review.gates?.[key]===true);
 return <section aria-label="本次评分门禁缺口与补充路径"><h4>{blocked?'为什么仍被门禁阻塞':'本次评分的门禁记录'}</h4>
 <Info warning>这里展示本条评分记录，不是当前授权或系统独立核验结果。{blocked&&(recordedPass?'门禁字段与阻塞状态不一致，请核对完整记录；本页不重算或覆盖后端结论。':'至少一项门禁未明确满足；可以先完成有依据的人工评审并保留缺口。')}本评分表不提交门禁确认；添加引文、提高分数或选择“采用为研究资料”不会自动解锁，也不批准策略投产。</Info>
 <Table headers={['门禁','本次记录','如何补充 / 继续核查']} rows={gates.map(([key,label,next])=>[
  label,review.gates?.[key]===true?'记录为满足（未独立核验）':review.gates?.[key]===false?'记录为不满足':'未提供 / 未知',next,
 ])}/>
 <p>先在“从原文建立可追溯证据”选中已发布 PDF 解析及页段，核对引文、填写主张或局限；回到评分表刷新并明确选取已有证据。七维未知项仍须逐项写明缺失原因，不能用高分替代证据。门禁未知将继续显示 BLOCKED_GATES。</p>
 </section>;
}
