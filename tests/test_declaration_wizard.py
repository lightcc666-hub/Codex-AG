import json
from pathlib import Path
import pytest
from fastapi import HTTPException
from apps.api.history_declarations import generate
from apps.api.history_research_ui import HistoryFlow,compute
from apps.api.core import digest
from test_history_gui import form,gui,Variable,Root


def declaration_form(tmp_path):
    history=form(tmp_path);old=json.loads(Path(history['declaration']).read_text())
    values={k:history[k] for k in ('sample','reference','license')}
    values.update(source_id=old['source_id'],format='json',volume='shares',amount='CNY',valid_from=old['valid_from'],valid_until=old['valid_until'],
        output_directory=str(tmp_path/'新声明'),sample_check_confirmed=True,local_research_confirmed=True)
    return history,values


def test_generated_declarations_drive_actual_research(tmp_path):
    history,values=declaration_form(tmp_path);result=generate(values)
    assert not result['license_authorized'] and result['effective_forward_days']==0
    declaration=json.loads(Path(result['declaration']).read_text());permission=json.loads(Path(result['permission']).read_text())
    for key,field in [('sample','sample_sha256'),('reference','reference_sha256'),('license','license_evidence_sha256')]:
        assert declaration[field]==digest(Path(history[key]).read_bytes())
    assert permission['license_evidence_sha256']==declaration['license_evidence_sha256']
    history.update(declaration=result['declaration'],permission=result['permission'])
    flow=HistoryFlow();prepared=flow.begin(history);report=compute(prepared);flow.finish(prepared,report)
    assert Path(history['output']).exists() and not report['license_authorized']
    before=Path(result['declaration']).read_bytes()
    with pytest.raises(ValueError,match='DIRECTORY_EXISTS'):generate(values)
    assert Path(result['declaration']).read_bytes()==before


@pytest.mark.parametrize('fault',['consent','source','unit','time','expired'])
def test_invalid_declaration_never_creates_directory(tmp_path,fault):
    _,v=declaration_form(tmp_path)
    if fault=='consent':v['local_research_confirmed']=False
    if fault=='source':v['source_id']='  '
    if fault=='unit':v['volume']='unknown'
    if fault=='time':v['valid_from']=v['valid_until']
    if fault=='expired':v['valid_until']='2001-01-01T00:00:00+08:00';v['valid_from']='2000-01-01T00:00:00+08:00'
    with pytest.raises((ValueError,HTTPException)):generate(v)
    assert not Path(v['output_directory']).exists()


def wizard(parent,values):
    from types import SimpleNamespace
    w=gui.DeclarationWindow.__new__(gui.DeclarationWindow)
    w.parent=SimpleNamespace(variables={k:Variable(v) for k,v in parent.items()},confirmed=Variable(True),status=Variable(''))
    w.window=Root();w.status=Variable('')
    w.variables={k:Variable(values[k]) for k in ('source_id','format','volume','amount','valid_from','valid_until','output_directory')}
    w.variables['format'].set('JSON');w.variables['volume'].set('股');w.variables['amount'].set('元')
    w.check_permission=Variable(True);w.research_permission=Variable(True)
    return w


def test_wizard_change_cancel_retry_and_select_generated_files(tmp_path):
    history,v=declaration_form(tmp_path);w=wizard(history,v)
    w.changed();w.submit()
    assert '分别确认' in w.status.get() and not Path(v['output_directory']).exists()
    w.window.destroy() # cancel does not invoke generation
    assert not Path(v['output_directory']).exists()
    w=wizard(history,v);w.submit()
    assert w.window.destroyed and not w.parent.confirmed.get()
    assert Path(w.parent.variables['declaration'].get()).is_file()
    assert Path(w.parent.variables['permission'].get()).is_file()


def test_changed_input_is_not_silently_rehashed_at_research(tmp_path):
    history,v=declaration_form(tmp_path);result=generate(v)
    history.update(declaration=result['declaration'],permission=result['permission'])
    Path(history['sample']).write_bytes(Path(history['sample']).read_bytes()+b' ')
    prepared=HistoryFlow().begin(history)
    with pytest.raises(ValueError,match='SAMPLE_REJECTED'):compute(prepared)
    assert not Path(history['output']).exists()
