"""Rejected artificial history inputs must give useful, data-free instructions."""
import json
from pathlib import Path
import pytest
from apps.api.history_declarations import generate
from apps.api.sample_inspection import SampleCheckFailed, sample_error_message
from test_user_history import history_inputs

@pytest.mark.parametrize('bad_high',['10.299999999999999','-1'])
def test_invalid_price_keeps_rejection_and_explains_constraints(tmp_path,bad_high):
    values,_=history_inputs();rows=json.loads(values[0]);rows[0]['high']=bad_high
    sample=tmp_path/'sample.json';sample.write_text(json.dumps(rows))
    reference=tmp_path/'reference.json';reference.write_bytes(values[1])
    license=tmp_path/'license.txt';license.write_bytes(values[2])
    destination=tmp_path/'declarations'
    form={'sample':str(sample),'reference':str(reference),'license':str(license),
          'source_id':'SELF_AUTHORED_SYNTHETIC_FORMAT_TEST','format':'json','volume':'shares','amount':'CNY',
          'valid_from':values[3]['valid_from'],'valid_until':values[3]['valid_until'],
          'sample_check_confirmed':True,'local_research_confirmed':True,'output_directory':str(destination)}
    with pytest.raises(SampleCheckFailed) as error:generate(form)
    assert 'INVALID_DAILY_BAR' in error.value.codes
    message=sample_error_message(error.value)
    assert '正数价格及最多6位小数' in message and '换算后为非负整数股数' in message
    assert '不要通过猜测或静默四舍五入' in message
    assert bad_high not in message and str(tmp_path) not in message
    assert not destination.exists()
