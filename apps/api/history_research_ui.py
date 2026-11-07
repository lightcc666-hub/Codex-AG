"""Local desktop controller. No HTTP, upload, queue, account or browser."""
from dataclasses import dataclass,replace
from pathlib import Path
from typing import Literal
import uuid
import hashlib
from pydantic import BaseModel, ConfigDict, Field
from .sample_inspection import strict_json
from .offline_research import research,parse_research_window
from .offline_report import write_new,render
from .history_input_files import FILES,HistoryInputError,read_input_file,file_validation_message

class HistoryForm(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    sample:str=Field(min_length=1)
    reference:str=Field(min_length=1)
    license:str=Field(min_length=1)
    declaration:str=Field(min_length=1)
    permission:str=Field(min_length=1)
    output:str=Field(min_length=1)
    name:str=Field(min_length=1,max_length=120)
    strategy:Literal['equal_weight','momentum','cash']='equal_weight'
    initial_cash:str=Field(pattern=r'^[0-9]{1,16}(?:\.[0-9]{1,12})?$')
    holding_days:int=Field(ge=1,le=252)
    top_n:int=Field(default=2,ge=1,le=100)
    stop_loss:str = '0.08'
    commission_rate:str = '0.0003'
    minimum_commission:str = '5.00'
    transfer_fee_treatment:Literal['separate','included_in_commission'] = 'separate'
    research_start_date:str=''
    research_end_date:str=''
    confirmed:bool

@dataclass(frozen=True)
class Prepared:
    token:str
    output:Path
    content:dict
    config:dict
    permission:str|None='USER_DECLARED_HISTORICAL_RESEARCH'


def report_output(value):
    output=Path(value).absolute()
    if output.suffix.lower()!='.html':raise ValueError('HTML_OUTPUT_REQUIRED')
    if not output.parent.is_dir():raise ValueError('OUTPUT_DIRECTORY_REQUIRED')
    if output.exists() or output.is_symlink():raise ValueError('OUTPUT_EXISTS')
    return output


def compute(prepared):
    v=prepared.content
    if prepared.permission=='SELF_AUTHORED_SYNTHETIC_RESEARCH':
        return research(v['sample'],v['reference'],v['license'],strict_json(v['declaration']),prepared.config,
                        'SELF_AUTHORED_SYNTHETIC_RESEARCH')
    if prepared.permission!='USER_DECLARED_HISTORICAL_RESEARCH':raise ValueError('EXAMPLE_CONFIRMATION_REQUIRED')
    return research(v['sample'],v['reference'],v['license'],strict_json(v['declaration']),prepared.config,
                    'USER_DECLARED_HISTORICAL_RESEARCH',historical_permission=strict_json(v['permission']))


class HistoryFlow:
    def __init__(self):self.active=None;self.cancelled=False;self.example_preview=None
    def begin(self, values):
        if self.active is not None:raise ValueError('RESEARCH_ALREADY_RUNNING')
        form=HistoryForm.model_validate(values)
        if not form.confirmed:raise ValueError('HISTORICAL_PERMISSION_REQUIRED')
        window=parse_research_window(form.research_start_date,form.research_end_date) if form.research_start_date or form.research_end_date else None
        output=report_output(form.output)
        content={}
        for key,_,_ in FILES:
            content[key]=read_input_file(key,getattr(form,key))
        config={'name':form.name,'strategy':form.strategy,
            'initial_cash':form.initial_cash,'holding_days':form.holding_days,'top_n':form.top_n,'stop_loss':form.stop_loss,
            'commission_rate':form.commission_rate,'minimum_commission':form.minimum_commission,
            'fee_model':'cn_a_history_v1','transfer_fee_treatment':form.transfer_fee_treatment}
        if window:config.update(research_start_date=window['start_date'],research_end_date=window['end_date'])
        prepared=Prepared(uuid.uuid4().hex,output,content,config)
        self.active=prepared.token;self.cancelled=False
        return prepared
    def preview_example(self, output):
        """Freeze bundled bytes for confirmation; never read the historical form."""
        if self.active is not None:raise ValueError('RESEARCH_ALREADY_RUNNING')
        output=report_output(output)
        base=Path(__file__).resolve().parents[2]/'examples/offline-research'
        content={}
        try:
            for key,name,limit in [('sample','sample.json',5*1024*1024),('reference','reference.json',4*1024*1024),
                                   ('license','license.txt',1024*1024),('declaration','declaration.json',65536),('config','config.json',65536)]:
                with (base/name).open('rb') as handle:raw=handle.read(limit+1)
                if not 0<len(raw)<=limit:raise ValueError('EXAMPLE_UNAVAILABLE')
                content[key]=raw
            from .quant import ExperimentInput
            config=strict_json(content.pop('config'))
            # This button deliberately exposes the existing fixed-fee tutorial.
            # Resolve engine defaults for preview rather than inventing UI defaults.
            if not isinstance(config,dict) or {'dataset_id','configuration_version_id'} & config.keys():raise ValueError('EXAMPLE_UNAVAILABLE')
            if config.pop('fee_model','legacy_fixed_v1')!='legacy_fixed_v1':raise ValueError('EXAMPLE_UNAVAILABLE')
            settings=ExperimentInput.model_validate({**config,'dataset_id':'offline-self-authored'}).model_dump()
            settings.pop('dataset_id');settings.pop('configuration_version_id');settings['fee_model']='legacy_fixed_v1'
        except Exception as exc:
            raise ValueError('EXAMPLE_UNAVAILABLE') from exc
        prepared=Prepared(uuid.uuid4().hex,output,content,settings,permission=None)
        self.active=prepared.token;self.cancelled=False;self.example_preview=prepared
        return prepared
    def confirm_example(self, prepared, confirmed):
        if self.active!=prepared.token or self.example_preview is not prepared:raise ValueError('RESEARCH_RESULT_STALE')
        if confirmed is not True or self.cancelled:raise ValueError('EXAMPLE_CONFIRMATION_REQUIRED')
        self.example_preview=None
        return replace(prepared,permission='SELF_AUTHORED_SYNTHETIC_RESEARCH')
    def cancel(self):
        if self.active is not None:self.cancelled=True
    def finish(self, prepared, result):
        if self.active!=prepared.token:raise ValueError('RESEARCH_RESULT_STALE')
        try:
            if self.cancelled:return {'status':'CANCELLED','message':'已取消导出；未写入报告。'}
            if prepared.permission is None:raise ValueError('EXAMPLE_CONFIRMATION_REQUIRED')
            expected_hash=hashlib.sha256(render(result).encode('utf-8')).hexdigest()
            write_new(prepared.output,result)
            return {'status':'COMPLETED','message':'报告已保存：'+str(prepared.output),'path':str(prepared.output),'sha256':expected_hash}
        finally:self.active=None;self.example_preview=None
    def failed(self, prepared):
        if self.active==prepared.token:self.active=None;self.example_preview=None


def example_summary(prepared):
    c=prepared.config
    strategy={'equal_weight':'代码排序选股、等额分配','momentum':'动量','cash':'现金对照'}[c['strategy']]
    return (f"使用附带自编样例和固定参数：{c['name']}\n策略：{strategy}；初始资金：{c['initial_cash']}元；持有周期：{c['holding_days']}个交易日。\n"
            f"每次选股最多 {c['top_n']} 只：等额策略按合格证券代码升序选择；动量按过去{c['lookback']}个交易日的收益排序，同分按代码排序。不是全股票池买入持有，不保证实际持仓始终等权；旧仓无法卖出时可超过本次选股数量。\n"
            f"研究止损比例{c['stop_loss']}（0.08=8%，不是建议）：按持仓成本与可用收盘价形成卖出意向，下一交易日尝试撮合；不保证损失封顶，后续信号可能再次买入。\n"
            f"简化费用假设：佣金比例{c['commission_rate']}，最低{c['minimum_commission']}元，卖出印花税比例{c['stamp_tax']}，未计过户费。\n"
            f"滑点{c['slippage_bps']}基点；事后全日成交量参与率{c['max_participation']}。这些是假设，不是券商报价或实际成交。\n"
            f"输出新文件：{prepared.output}\n主表单的历史文件与参数保留；本次仅使用附带样例。\n"
            "合成结果不证明收益或数据授权，真实观察为0，不创建账户，不开启交易；不会自动打开浏览器。\n确认开始本次合成演示？")


def error_message(error):
    if isinstance(error,HistoryInputError):return error.message()
    file_hint=file_validation_message(error)
    if file_hint:return file_hint
    from .sample_inspection import SampleCheckFailed,sample_error_message
    if isinstance(error,SampleCheckFailed):return sample_error_message(error)
    from pydantic import ValidationError
    if isinstance(error,ValidationError):
        guidance={'name':'报告名称须为1—120个字符。','strategy':'请选择代码排序选股、动量或现金对照。',
            'holding_days':'持有周期须为1—252个交易日的整数。',
            'top_n':'每次选股最多数量须为1—100的整数；不是总持仓数量上限。',
            'stop_loss':'研究止损比例须为0—1的普通十进制数，例如0.08；0仅关闭本项，不含百分号。',
            'initial_cash':'初始资金须大于0且不超过1000000000000元，最多两位小数。',
            'commission_rate':'佣金率须为0—0.1之间的小数比例，例如0.0003；不要输入百分号。',
            'minimum_commission':'最低佣金须为0—100000元，最多两位小数。'}
        hints=[]
        for item in error.errors():
            location=item.get('loc',())
            if len(location)==1 and location[0] in guidance and guidance[location[0]] not in hints:
                hints.append(guidance[location[0]])
        if hints:return ' '.join(hints)+' 未导出报告。'
        return '输入或声明格式不正确。请核对必选文件、参数和许可 JSON；未导出报告。'
    code=str(error) if isinstance(error,ValueError) else ''
    messages={'HOLDING_DAYS_INTEGER_REQUIRED':'持有周期须为1—252个交易日的整数；未导出报告。',
      'TOP_N_INTEGER_REQUIRED':'每次选股最多数量须为1—100的整数；未导出报告。',
      'EXAMPLE_UNAVAILABLE':'附带样例缺失或配置不兼容，请核对完整项目文件；未读取你的历史文件、未导出报告。',
      'EXAMPLE_CONFIRMATION_REQUIRED':'请明确确认本次自编样例演示；未导出报告。',
      'OFFLINE_DECIMAL_FORMAT':'资金、费用与研究止损参数须使用普通十进制数字，不含百分号、千位逗号或科学计数法；佣金率例如0.0003，止损比例例如0.08，金额例如100000.00。未导出报告。',
      'FEE_DATE_UNSUPPORTED':'税费规则仅覆盖2015-08-01至2026-11-06；所选时段缺少规则证据，未生成报告。',
      'FEE_MARKET_UNSUPPORTED':'历史税费仅支持沪深主板境内A股，未生成报告。',
      'FEE_BUNDLED_COMMISSION_TOO_SMALL':'声明佣金已含过户费，但佣金不足覆盖该费用；请核对佣金设置。',
      'FEE_CONFIG_CONFLICT':'历史规则与固定税率设置冲突，请勿同时指定。',
      'HISTORICAL_PRICES_OUTSIDE_LIMITS':'行情最高或最低价超出声明涨跌停价，请核对价格、单位与当日规则；未生成报告。','OUTPUT_EXISTS':'输出文件已存在，请选择新文件名。旧文件未覆盖。',
      'HISTORICAL_PERMISSION_REQUIRED':'请勾选本次研究许可确认；样本检查许可不能代替回测许可。',
      'INPUT_FILE_REQUIRED':'请选择全部五个有效文件。', 'INPUT_SIZE':'输入文件为空或超过标注的大小上限。',
      'HTML_OUTPUT_REQUIRED':'报告文件名必须以 .html 结尾。','OUTPUT_DIRECTORY_REQUIRED':'请选择已存在的输出文件夹。',
      'RESEARCH_ALREADY_RUNNING':'研究正在进行，请等待或取消导出。',
      'HISTORICAL_PERMISSION_BINDING':'许可声明的来源或许可原件摘要不匹配，请核对原文件。',
      'HISTORICAL_PERMISSION_EXPIRED_OR_NOT_YET_VALID':'研究许可当前未生效或已过期。',
      'HISTORICAL_LIMIT_PRICES_REQUIRED':'历史行情缺少明确涨跌停价格，当前模式拒绝估算。',
      'HISTORICAL_EXPLICIT_TRADING_BASIS_REQUIRED':'完整原件每行须明确交易状态、已知公司行为标记及原始价；所选研究区间须全部为NONE，不支持跨公司行为回测。不要删除事件或改标记。',
      'RESEARCH_WINDOW_PAIR_REQUIRED':'研究起止日期须同时填写，或同时留空研究全文件。',
      'RESEARCH_WINDOW_DATE_INVALID':'研究日期须为有效的YYYY-MM-DD，不自动推断或修正。',
      'RESEARCH_WINDOW_ORDER_INVALID':'研究开始日期须早于结束日期，至少包含两个有效会话。',
      'RESEARCH_WINDOW_OUTSIDE_SOURCE':'研究区间超出原件日期覆盖，不会自动裁剪。',
      'RESEARCH_WINDOW_SESSION_REQUIRED':'起止日期须对应原件中的开市会话，不自动改到前后交易日。',
      'RESEARCH_WINDOW_UNKNOWN_ACTION':'完整原件存在UNKNOWN公司行为，不能通过选择区间隐藏未知事实。',
      'OFFLINE_SAMPLE_REJECTED':'行情、摘要、单位、时点或交易日历检查未通过，请按历史文件说明核对。'}
    if isinstance(error,FileExistsError):return messages['OUTPUT_EXISTS']
    return messages.get(code,'研究未完成；未导出报告。请检查文件读取权限与声明内容，旧文件不会被覆盖。')


def open_completed_report(receipt, *, opener=None):
    """Explicit button action only. Tests inject opener; never called automatically."""
    import stat
    if not isinstance(receipt,dict) or receipt.get('status')!='COMPLETED':raise ValueError('REPORT_NOT_READY')
    path=Path(receipt.get('path',''))
    if not path.is_absolute() or path.suffix.lower()!='.html' or path.is_symlink():raise ValueError('REPORT_CHANGED')
    if not stat.S_ISREG(path.stat().st_mode):raise ValueError('REPORT_CHANGED')
    with path.open('rb') as handle:raw=handle.read(32*1024*1024+1)
    if len(raw)>32*1024*1024 or hashlib.sha256(raw).hexdigest()!=receipt.get('sha256'):raise ValueError('REPORT_CHANGED')
    if opener is None:
        import webbrowser
        opener=webbrowser.open
    if not opener(path.as_uri()):raise ValueError('REPORT_OPEN_FAILED')
