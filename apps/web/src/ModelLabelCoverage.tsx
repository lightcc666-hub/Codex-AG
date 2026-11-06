import type { Row } from './api';
import { Info, Table, JsonDetails } from './ui';
export function ModelLabelCoverage({value,featureExclusions}:{value?:Row;featureExclusions?:Row}) {
 return <section aria-label="模型标签覆盖与幸存者风险"><h3>标签覆盖与样本选择风险</h3>
 <Info warning>指标仅针对最终能取得标签的样本。未来停牌、退市或缺失终值可能改变样本组成；不把未知回报补为零。覆盖率分母仅为已有特征且标签未跨分区的候选，不是全市场。即使100%也不能证明退市证券完整或没有幸存者偏差。</Info>
 {value?<Table headers={['分区','特征就绪候选','边界净化','边界内候选','有标签 / 不可用','标签覆盖率','排除原因']} rows={Object.entries(value.partitions||{}).map(([name,v]:[string,any])=>[name,v.feature_ready_candidates,v.boundary_purged,v.within_boundary_candidates,`${v.labelled} / ${v.unavailable_labels}`,v.label_coverage_ratio==null?'不可计算':`${(100*v.label_coverage_ratio).toFixed(1)}%`,JSON.stringify(v.reason_counts)])}/>:<Info>旧报告未记录标签候选分母与排除明细，不能补称覆盖完整；需要显式新建实验重算。</Info>}
 <JsonDetails title="特征阶段排除（不在标签覆盖率分母内）" value={featureExclusions}/><JsonDetails title="标签覆盖固定口径与分区外候选" value={value}/></section>;
}
