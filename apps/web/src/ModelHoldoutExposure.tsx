import type { Row } from './api';
import { Info, JsonDetails } from './ui';
export function ModelHoldoutExposure({current,frozen}:{current?:Row;frozen?:Row}) {
 return <section aria-label="留出集当前复用风险"><h3>留出集当前复用风险</h3>
 <Info warning>{current?.current_reuse_detected===true?'已有其他研究预约与该日期范围重叠；不能用重复候选比较后的最好结果作为独立验证。':current?.current_reuse_detected===false?'暂未记录其他重叠预约；这不证明未看过数据或独立盲测。':'当前访问历史不可确认或尚未预约；不能推断留出集未暴露。'}</Info>
 <Info>训练、验证选参与最终评价分开。下面的运行时记录是当时状态，当前提示会随后续研究更新；不改写旧报告。按完整输入日期保守匹配，失败/取消预约也保留，不等于确认读取全部最终标签。仅限探索性研究，不自动晋级。</Info>
 <JsonDetails title="当前重叠研究预约（不是收益排名）" value={current}/><JsonDetails title="原运行时冻结的留出集记录" value={frozen}/></section>;
}
