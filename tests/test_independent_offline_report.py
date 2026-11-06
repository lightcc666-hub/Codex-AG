"""Independent passive HTML and exclusive publication boundary checks."""
from html.parser import HTMLParser
import pytest
from apps.api.core import digest
from apps.api import offline_report as report
from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable


def fixture():
    attack='</pre><script>alert(1)</script><img src="https://example.invalid/x" onerror="alert(2)">' 
    data={'schema_version':'offline-synthetic-research-v1','synthetic':True,'live_enabled':False,
          'account_created':False,'effective_forward_days':0,'configuration':{'name':attack},
          'warnings':[attack],'result':{'metrics':{attack:attack},'equity_curve':[{'day':attack}],'trades':[{'symbol':attack}]},
          'cash_baseline':{'metrics':{}},'equal_weight_baseline':{'metrics':{}}}
    data['result_sha256']=digest(data);return data

class Tags(HTMLParser):
    def __init__(self):super().__init__();self.tags=[]
    def handle_starttag(self,tag,attrs):self.tags.append((tag,dict(attrs)))


def test_all_untrusted_text_is_passive():
    content=report.render(fixture());parser=Tags();parser.feed(content)
    assert not any(t in {'script','img','iframe','object','embed','form','a','link','base'} for t,_ in parser.tags)
    assert not any(k.startswith('on') or k in {'href','src','srcdoc'} for _,attrs in parser.tags for k in attrs)
    assert '&lt;script&gt;' in content
    assert any(t=='meta' and a.get('http-equiv')=='Content-Security-Policy' and "default-src 'none'" in a['content'] for t,a in parser.tags)


def test_bad_digest_and_permission_flags_rejected_before_file(tmp_path):
    for key,value in [('result_sha256','0'*64),('live_enabled',True),('account_created',True),('synthetic',False),('effective_forward_days',1)]:
        data=fixture();data[key]=value
        if key!='result_sha256':data['result_sha256']=digest({k:v for k,v in data.items() if k!='result_sha256'})
        with pytest.raises(ValueError,match='OFFLINE_REPORT_INVALID'):report.write_new(tmp_path/'out.html',data)
        assert not (tmp_path/'out.html').exists() and not list(tmp_path.glob('.offline-report-*'))

@pytest.mark.parametrize('symlink',[False,True])
def test_existing_output_never_replaced(tmp_path,symlink):
    target=tmp_path/'out.html';original=tmp_path/'original';original.write_text('KEEP')
    if symlink:target.symlink_to(original)
    else:target.write_text('KEEP')
    with pytest.raises(FileExistsError):report.write_new(target,fixture())
    assert target.read_text()=='KEEP' and original.read_text()=='KEEP'
    assert not list(tmp_path.glob('.offline-report-*'))


@pytest.mark.parametrize('replace_owner',[False,True])
def test_owner_lost_during_render_cannot_publish(tmp_path,monkeypatch,replace_owner):
    root=tmp_path/'managed';owner=RuntimeWriter(root);original=report.render;replacements=[]
    def revoke(data):
        content=original(data);owner.close()
        if replace_owner:replacements.append(RuntimeWriter(root))
        return content
    monkeypatch.setattr(report,'render',revoke)
    try:
        with pytest.raises(WriterUnavailable):report.write_new(root/'out.html',fixture())
        assert not (root/'out.html').exists()
    finally:
        owner.close()
        for replacement in replacements:replacement.close()


def test_size_limit_leaves_no_temporary(tmp_path,monkeypatch):
    monkeypatch.setattr(report,'render',lambda _: 'x'*(32*1024*1024+1))
    with pytest.raises(ValueError,match='REPORT_SIZE_LIMIT'):report.write_new(tmp_path/'out.html',fixture())
    assert not list(tmp_path.iterdir())
