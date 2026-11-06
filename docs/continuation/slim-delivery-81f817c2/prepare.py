import hashlib,json,re,shutil
from pathlib import Path
repo=Path('/workspace/Codex-AG-action-pit');source=Path('/workspace/research-candidate-81f817c2');target=Path('/workspace/research-slim-81f817c2');out=Path(__file__).parent;docs=repo/'docs/continuation/slim-delivery-81f817c2'
assert not target.exists()
base=json.loads((repo/'docs/continuation/research-delivery-81f817c2/delivery-manifest.json').read_text())
selected={}
for row in base['files']:
 p=source/row['path'];data=p.read_bytes()
 assert hashlib.sha256(data).hexdigest()==row['sha256'],row['path']
 if row['path'] in ('AGENTS.md','PRD.md','Plan.md','README.md','apps/web/README.md') or row['path'].startswith('docs/'):continue
 selected[row['path']]=(data,'81f817c2:'+row['path'])
selected['README.md']=((docs/'README.delivery.md').read_bytes(),'delivery-overlay:README.delivery.md')
selected['REDISTRIBUTION.md']=((docs/'REDISTRIBUTION.md').read_bytes(),'delivery-overlay:REDISTRIBUTION.md')
selected['apps/web/README.md']=('# 精简候选前端\n\n安装、使用及验收限制请看[根目录说明](../../README.md)。本目录不包含开发测试套件。\n'.encode(),'delivery-overlay:web-readme')
text=(source/'docs/OFFLINE_RESEARCH.md').read_text().replace('(RESEARCH_QUICKSTART.md)','(../README.md)')
selected['docs/OFFLINE_RESEARCH.md']=(text.encode(),'delivery-overlay:offline-research-link')
selected['docs/OFFLINE_SAMPLE_CHECK.md']=((source/'docs/OFFLINE_SAMPLE_CHECK.md').read_bytes(),'81f817c2:docs/OFFLINE_SAMPLE_CHECK.md')
notices=[];licenses=[]
for name in ('react','react-dom','scheduler','lucide-react','vite'):
 matches=list((source/'apps/web/node_modules/.pnpm').glob(name+'@*/node_modules/'+name+'/package.json'));assert len(matches)==1,(name,len(matches))
 package=matches[0];meta=json.loads(package.read_text());license=package.parent/'LICENSE'
 if not license.exists():license=package.parent/'LICENSE.md'
 content=license.read_text();digest=hashlib.sha256(license.read_bytes()).hexdigest()
 notices.append(f"===== {name} {meta['version']} | license: {meta.get('license')} | source LICENSE SHA256: {digest} =====\n\n{content}\n")
 licenses.append({'package':name,'version':meta['version'],'declared_license':meta.get('license'),'license_sha256':digest})
selected['THIRD_PARTY_NOTICES.txt']=('\n'.join(notices).encode(),'installed-official-packages:license-texts')
target.mkdir()
files=[]
for name,(content,origin) in sorted(selected.items()):
 p=target/name;p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('xb') as f:f.write(content)
 files.append({'path':name,'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest(),'origin':origin})
missing=[]
for name,(data,_) in selected.items():
 if name.endswith('.md'):
  for url in re.findall(r'\]\(([^)]+)\)',data.decode()):
   if '://' in url or url.startswith('#'):continue
   rel=url.split('#')[0]
   if not (target/name).parent.joinpath(rel).resolve().exists():missing.append({'document':name,'link':url})
assert not missing,missing
manifest={'application_commit':base['commit'],'overlay_scope':'documentation and third party notices only','uploaded':False,'archive_created':False,'files':files,'file_count':len(files),'total_bytes':sum(f['bytes'] for f in files),'markdown_missing_links':missing,'license_sources':licenses}
(out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in manifest.items() if k!='files'},ensure_ascii=False))
