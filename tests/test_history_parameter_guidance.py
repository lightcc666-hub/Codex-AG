import pytest
from pydantic import ValidationError
from apps.api.quant import ExperimentInput
from apps.api.history_research_ui import error_message
from test_history_gui import form,window
from pathlib import Path

@pytest.mark.parametrize('field,value,expected',[('initial_cash','0','初始资金'),('minimum_commission','1.001','最低佣金'),('commission_rate','0.2','佣金率'),('holding_days',253,'持有周期')])
def test_engine_errors_identify_parameter_without_echoing_input(field,value,expected):
    with pytest.raises(ValidationError) as caught:ExperimentInput.model_validate({'name':'test','dataset_id':'fixture',field:value})
    text=error_message(caught.value)
    assert expected in text and '未导出报告' in text

def test_decimal_format_explains_common_user_inputs():
    text=error_message(ValueError('OFFLINE_DECIMAL_FORMAT'))
    assert '百分号' in text and '0.0003' in text


def test_desktop_bad_period_then_corrected_retry(tmp_path,monkeypatch):
    values=form(tmp_path);w=window(values,monkeypatch)
    w.variables['holding_days'].set('1.5');w.start()
    assert '持有周期须为1—252' in w.status.get()
    assert w.flow.active is None and not Path(values['output']).exists()
    w.variables['holding_days'].set('2');w.start();w.poll()
    assert '报告已保存' in w.status.get() and Path(values['output']).exists()
