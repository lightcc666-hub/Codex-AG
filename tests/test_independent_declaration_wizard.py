"""Independent local declaration generation; artificial data, no Tk or browser."""
import json
from pathlib import Path
import pytest
from apps.api import history_declarations as module
from apps.api.core import digest
from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable
from test_user_history import history_inputs

@pytest.fixture
def form(tmp_path):
    values,rights=history_inputs();result={}
    for key,raw in zip(('sample','reference','license'),values[:3]):
        p=tmp_path/key;p.write_bytes(raw);result[key]=str(p)
    return {**result,'output_directory':str(tmp_path/'new'),'source_id':rights['source_id'],'format':'json',
            'volume':'shares','amount':'CNY','valid_from':rights['valid_from'],'valid_until':rights['valid_until'],
            'sample_check_confirmed':True,'local_research_confirmed':True}


def test_generated_digests_match_exact_original_bytes_and_no_rights_upgrade(form):
    result=module.generate(form)
    declaration=json.loads(Path(result['declaration']).read_text());permission=json.loads(Path(result['permission']).read_text())
    for name,field in [('sample','sample_sha256'),('reference','reference_sha256'),('license','license_evidence_sha256')]:
        assert declaration[field]==digest(Path(form[name]).read_bytes())
    assert permission['license_evidence_sha256']==declaration['license_evidence_sha256']
    assert declaration['permission_scope']=='OFFLINE_SAMPLE_CHECK' and permission['scope']=='LOCAL_BACKTEST_ONLY'
    assert result['license_authorized'] is False and result['effective_forward_days']==0

@pytest.mark.parametrize('update',[
    {'source_id':' \t '},{'volume':'unknown'},{'amount':'unknown'},{'valid_from':'2020-01-01'},
    {'valid_until':'2000-01-01T00:00:00Z'},{'local_research_confirmed':False},{'sample_check_confirmed':False},
])
def test_invalid_form_never_creates_directory(form,update):
    with pytest.raises(Exception):module.generate({**form,**update})
    assert not Path(form['output_directory']).exists()


def test_exclusive_directory_race_keeps_competing_content(form,monkeypatch):
    original=module.inspect_sample;output=Path(form['output_directory'])
    def race(*args):
        result=original(*args);output.mkdir();(output/'KEEP').write_text('original');return result
    monkeypatch.setattr(module,'inspect_sample',race)
    with pytest.raises(FileExistsError):module.generate(form)
    assert sorted(p.name for p in output.iterdir())==['KEEP']


def test_partial_failure_retained_and_not_adopted_on_retry(form,monkeypatch):
    output=Path(form['output_directory']);original=module.os.open
    def fail_second(path,*args,**kwargs):
        if Path(path).name=='research-permission.json':raise OSError('SECRET_FAILURE_PATH')
        return original(path,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(module.os,'open',fail_second)
        with pytest.raises(OSError):module.generate(form)
    first=(output/'declaration.json').read_bytes()
    with pytest.raises(ValueError,match='DIRECTORY_EXISTS'):module.generate(form)
    assert (output/'declaration.json').read_bytes()==first and not (output/'research-permission.json').exists()
    retry=module.generate({**form,'output_directory':str(output.with_name('fresh-retry'))})
    assert Path(retry['permission']).is_file()


def test_directory_replacement_after_first_file_rejected(form,monkeypatch):
    output=Path(form['output_directory']);old=output.with_name('retained-original');original=module.os.fsync;swapped=[]
    def swap(fd):
        original(fd)
        if not swapped:
            swapped.append(True);output.rename(old);output.mkdir();(output/'KEEP').write_text('untouched')
    monkeypatch.setattr(module.os,'fsync',swap)
    with pytest.raises(WriterUnavailable,match='DIRECTORY_CHANGED'):module.generate(form)
    assert (old/'declaration.json').is_file() and not (old/'research-permission.json').exists()
    assert sorted(p.name for p in output.iterdir())==['KEEP']


def test_owner_loss_before_mkdir_does_not_write(form,tmp_path,monkeypatch):
    owner=RuntimeWriter(tmp_path/'managed');form={**form,'output_directory':str(tmp_path/'managed'/'new')}
    original=module.inspect_sample
    def revoke(*args):
        result=original(*args);owner.close();return result
    monkeypatch.setattr(module,'inspect_sample',revoke)
    try:
        with pytest.raises(WriterUnavailable):module.generate(form)
        assert not Path(form['output_directory']).exists()
    finally:owner.close()

class Var:
    def __init__(self,value):self.value=value
    def get(self):return self.value
    def set(self,value):self.value=value

@pytest.mark.parametrize('fail',[False,True])
def test_fake_dialog_only_adopts_complete_success_and_resets_consent(form,monkeypatch,fail):
    import importlib.util
    from types import SimpleNamespace
    path=Path(__file__).resolve().parents[1]/'scripts/history-research-gui.py'
    spec=importlib.util.spec_from_file_location('independent_wizard_ui',path);gui=importlib.util.module_from_spec(spec);spec.loader.exec_module(gui)
    dialog=gui.DeclarationWindow.__new__(gui.DeclarationWindow)
    dialog.parent=SimpleNamespace(variables={k:Var(form[k]) for k in ('sample','reference','license')},confirmed=Var(True),status=Var(''))
    dialog.parent.variables.update(declaration=Var('old-declaration'),permission=Var('old-permission'))
    dialog.variables={k:Var(form[k]) for k in ('source_id','format','volume','amount','valid_from','valid_until','output_directory')}
    for key,value in [('format','JSON'),('volume','股'),('amount','元')]:dialog.variables[key].set(value)
    dialog.check_permission=Var(True);dialog.research_permission=Var(True);dialog.status=Var('');closed=[]
    dialog.window=SimpleNamespace(destroy=lambda:closed.append(True))
    if fail:monkeypatch.setattr(module,'generate',lambda _:(_ for _ in ()).throw(OSError('SECRET_PATH')))
    dialog.submit()
    if fail:
        assert dialog.parent.variables['declaration'].get()=='old-declaration'
        assert dialog.parent.variables['permission'].get()=='old-permission'
        assert not dialog.check_permission.get() and not dialog.research_permission.get() and not closed
        assert 'SECRET_PATH' not in dialog.status.get()
        assert not Path(form['output_directory']).exists()
    else:
        assert Path(dialog.parent.variables['declaration'].get()).is_file()
        assert Path(dialog.parent.variables['permission'].get()).is_file()
        assert dialog.parent.confirmed.get() is False and closed==[True]
