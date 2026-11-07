"""Self-authored inputs only; desktop handlers without Tk, clipboard or browser."""
import io
import json
from pathlib import Path

import pytest

from test_history_gui import window, gui
from test_declaration_wizard import wizard
from apps.api.history_input_files import FILES
from apps.api.history_research_ui import HistoryFlow, compute, error_message


def empty_form(tmp_path):
    return dict(sample='', reference='', license='', declaration='', permission='',
                output=str(tmp_path/'new.html'), name='自制格式测试', strategy='cash',
                initial_cash='100000.00', holding_days=5, confirmed=True)


def test_missing_files_identified_in_main_window(tmp_path, monkeypatch):
    w=window(empty_form(tmp_path), monkeypatch)
    w.start()
    assert '历史行情 CSV / JSON' in w.status.get()
    assert '本地研究许可声明 JSON' in w.status.get()
    assert '中文声明向导' in w.status.get()
    assert w.flow.active is None and not w.states
    assert not Path(w.variables['output'].get()).exists()


def test_missing_file_identified_in_declaration_window(tmp_path):
    values=dict(source_id='SELF_AUTHORED_TEST_ONLY',format='json',volume='shares',amount='CNY',
                valid_from='2020-01-01T00:00:00+08:00', valid_until='2099-01-01T00:00:00+08:00',
                output_directory=str(tmp_path/'new-statements'))
    form=empty_form(tmp_path)
    form.update(sample='not-read-sample',reference='not-read-reference')
    w=wizard(form,values);w.submit()
    assert '许可原件' in w.status.get()
    assert '主窗口' in w.status.get()
    assert not w.window.destroyed and not w.check_permission.get() and not w.research_permission.get()
    assert not Path(values['output_directory']).exists()


@pytest.mark.parametrize('key,label,limit', FILES)
@pytest.mark.parametrize('fault', ['missing','directory','empty','denied','oversize'])
def test_file_role_errors_block_before_computation(tmp_path, monkeypatch, key, label, limit, fault):
    form=empty_form(tmp_path)
    for role,_,_ in FILES:
        path=tmp_path/role;path.write_bytes(b'not parsed: input failure first')
        form[role]=str(path)
    target=Path(form[key])
    if fault=='missing':form[key]=str(tmp_path/'PRIVATE_NOT_PRESENT')
    if fault=='directory':form[key]=str(tmp_path)
    if fault=='empty':
        target=tmp_path/'empty';target.touch();form[key]=str(target)
    original=Path.open
    reads=[]
    class Oversize(io.BytesIO):
        def read(self,n=-1):reads.append(n);return super().read(n)
    def open_input(path,*args,**kwargs):
        if path==target and fault=='denied':raise PermissionError('SECRET_CONTENT_AND_LOCAL_PATH')
        # Exercise each real entry-point size bound without writing large fixtures.
        if path==target and fault=='oversize':return Oversize(b'x'*(limit+1))
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',open_input)
    flow=HistoryFlow()
    with pytest.raises(ValueError) as exc:flow.begin(form)
    message=error_message(exc.value)
    assert label in message and '主窗口' in message
    assert 'PRIVATE_NOT_PRESENT' not in message and 'SECRET_CONTENT' not in message
    assert str(tmp_path) not in message
    assert flow.active is None and not Path(form['output']).exists()
    if fault=='oversize':assert f'{limit//1024} KiB' in message and reads==[limit+1]
    if fault=='denied':assert '读取权限' in message


def test_real_small_oversize_statement_and_wizard_read_failure(tmp_path,monkeypatch):
    from apps.api.history_declarations import generate
    form=empty_form(tmp_path)
    for role,_,_ in FILES:
        p=tmp_path/role;p.write_bytes(b'placeholder');form[role]=str(p)
    Path(form['permission']).write_bytes(b'x'*65537)
    with pytest.raises(ValueError) as exc:HistoryFlow().begin(form)
    assert '本地研究许可声明 JSON' in error_message(exc.value) and '64 KiB' in error_message(exc.value)
    values={k:form[k] for k in ('sample','reference','license')}
    values.update(source_id='SELF_AUTHORED_ONLY',format='json',volume='shares',amount='CNY',
                  valid_from='2020-01-01T00:00:00+08:00',valid_until='2099-01-01T00:00:00+08:00',
                  sample_check_confirmed=True,local_research_confirmed=True,
                  output_directory=str(tmp_path/'new-declarations'))
    original=Path.open
    def denied(path,*args,**kwargs):
        if path==Path(form['license']):raise PermissionError('PRIVATE_LICENSE_CONTENT')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',denied)
    with pytest.raises(ValueError) as exc:generate(values)
    message=gui.declaration_error(exc.value)
    assert '许可原件' in message and '读取权限' in message and 'PRIVATE_LICENSE_CONTENT' not in message
    assert not Path(values['output_directory']).exists()


def test_example_then_own_artificial_files_wizard_retry_and_report(tmp_path,monkeypatch):
    from test_user_history import history_inputs
    from test_desktop_example import dialogs
    values=empty_form(tmp_path);w=window(values,monkeypatch)
    monkeypatch.setattr(gui,'open_completed_report',lambda *_:pytest.fail('automatic browser'))
    example=tmp_path/'自编演示.html';dialogs(monkeypatch,example)
    w.start_example();w.poll();example_before=example.read_bytes()
    assert all(w.variables[k].get()=='' for k,_,_ in FILES)
    w.start();assert '历史行情 CSV / JSON' in w.status.get() and w.flow.active is None

    # Artificial data deliberately exercises the user-declared file contract;
    # no actual provider, permission, or historical timestamp is being certified.
    raw,_=history_inputs()
    for key,content in zip(('sample','reference','license'),raw[:3]):
        path=tmp_path/(key+' 自制样本.json');path.write_bytes(content);w.variables[key].set(str(path))
    w.changed()
    v=dict(source_id='SELF_AUTHORED_HISTORY_FORMAT_TEST',format='json',volume='shares',amount='CNY',
           valid_from=raw[3]['valid_from'],valid_until=raw[3]['valid_until'],
           output_directory=str(tmp_path/'用户声明 自制测试'))
    d=wizard({k:x.get() for k,x in w.variables.items()},v);d.parent=w
    # No permission preselected: rejection, explicit reaffirmation, then retry.
    d.changed();d.submit()
    assert '分别确认' in d.status.get() and not Path(v['output_directory']).exists()
    d.check_permission.set(True);d.research_permission.set(True);d.submit()
    assert d.window.destroyed and not w.confirmed.get()
    captured=[]
    def run(p):
        result=compute(p);captured.append(result);return result
    monkeypatch.setattr(gui,'compute',run)
    w.confirmed.set(True);w.start();w.poll()
    result=captured[0];report=Path(values['output']).read_text()
    assert result['mode']=='OFFLINE_USER_DECLARED_HISTORY'
    assert result['license_authorized'] is False and result['effective_forward_days']==0
    assert result['live_enabled'] is False and result['real_shadow_start']=='BLOCKED'
    assert result['account_created'] is False
    assert '用户提供历史行情文件' in report and '未独立验证' in report
    assert 'SELF_AUTHORED_HISTORY_FORMAT_TEST' in report
    assert '事后全日成交量' in report and '费用模型' in report
    assert example.read_bytes()==example_before
    assert not w.confirmed.get()


def test_wrong_statement_and_source_change_remain_blocked(tmp_path):
    from test_history_gui import form
    values=form(tmp_path);flow=HistoryFlow()
    wrong=flow.begin({**values,'permission':values['declaration']})
    with pytest.raises(ValueError) as exc:compute(wrong)
    # Domain validation must never be mislabeled as a missing desktop selector.
    assert '文件选择未完成' not in error_message(exc.value)
    flow.failed(wrong)
    original=Path(values['sample']).read_bytes()
    changed=tmp_path/'source-revision.json';changed.write_bytes(original+b' ')
    p=flow.begin({**values,'sample':str(changed)})
    with pytest.raises(ValueError) as exc:compute(p)
    assert '声明摘要不符' in error_message(exc.value)
    assert not Path(values['output']).exists()


def test_declared_company_action_still_blocks_report(tmp_path):
    from test_declaration_wizard import declaration_form
    from apps.api.history_declarations import generate
    values,decl=declaration_form(tmp_path)
    rows=json.loads(Path(values['sample']).read_bytes());rows[0]['company_action']='DIVIDEND'
    altered=tmp_path/'有分红的自制样本.json';altered.write_text(json.dumps(rows))
    values['sample']=decl['sample']=str(altered)
    statements=generate(decl);values.update({key:statements[key] for key in ('declaration','permission')})
    p=HistoryFlow().begin(values)
    with pytest.raises(ValueError) as exc:compute(p)
    assert '公司行为' in error_message(exc.value)
    assert not Path(values['output']).exists()
