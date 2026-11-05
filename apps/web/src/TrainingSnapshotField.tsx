import type {Row} from './api';
import {Field,Info} from './ui';
export function TrainingSnapshotField({value,datasets,onChange}:{value:string;datasets:Row[];onChange:(value:string)=>void}){
 const found=datasets.some(d=>d.id===value);
 return <Field label="模型训练快照"><select aria-label="模型训练快照" required value={value} onChange={e=>onChange(e.target.value)}><option value="">请明确选择训练快照</option>{value&&!found&&<option value={value} disabled>传入快照尚不可用：{value}</option>}{datasets.map(d=><option key={d.id} value={d.id}>{d.name} · {d.id} · {d.synthetic?'合成数据':'用户声明导入'}</option>)}</select>{value&&!found&&<Info warning>目标快照未加载或不存在，不能创建训练实验。请核对快照，不会自动选择列表第一项。</Info>}</Field>;
}
