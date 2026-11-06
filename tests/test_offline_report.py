import os,subprocess,sys,json
from pathlib import Path
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[1]
class Elements(HTMLParser):
    def __init__(self):super().__init__();self.tags=[]
    def handle_starttag(self,tag,attrs):self.tags.append((tag,dict(attrs)))


def test_actual_html_cli_new_report_without_runtime(tmp_path):
    out=tmp_path/'研究报告.html';runtime=tmp_path/'unused'
    command=[sys.executable,str(ROOT/'scripts/offline-research.py'),'--example','--confirm-self-authored-research','--format','html','--output',str(out)]
    result=subprocess.run(command,cwd=tmp_path,env={**os.environ,'ASHARE_VAR_DIR':str(runtime)},capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    summary=json.loads(result.stdout)
    assert summary['sessions']==80 and summary['simulated_trades']>0
    content=out.read_text();parsed=Elements();parsed.feed(content)
    assert '每日净值' in content and '未创建模拟账户' in content
    assert not runtime.exists() and not list(tmp_path.glob('*.sqlite'))
    assert not any(tag in {'script','iframe','form','object','embed','link'} for tag,_ in parsed.tags)
    before=out.read_bytes()
    again=subprocess.run(command,capture_output=True,text=True,timeout=30)
    assert again.returncode==2 and out.read_bytes()==before
    denied=subprocess.run([v for v in command if v!='--confirm-self-authored-research'][:-1]+[str(tmp_path/'denied.html')],capture_output=True,text=True,timeout=30)
    assert denied.returncode==2 and not (tmp_path/'denied.html').exists()
