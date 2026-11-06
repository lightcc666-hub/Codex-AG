"""Install pinned Python dependencies with invocation-local official source settings."""
import os
from pathlib import Path
import re
import subprocess
import sys


def install_environment(original):
    # Do not edit the parent environment, network settings, or user config files.
    result={k:v for k,v in original.items() if not k.upper().startswith('PIP_')}
    result['PIP_CONFIG_FILE']=os.devnull
    return result


def main():
    root=Path(__file__).resolve().parents[1]
    if Path(sys.prefix).resolve()!=(root/'.venv').resolve():
        raise SystemExit('PROJECT_VENV_REQUIRED')
    locks=[root/'requirements.lock']
    if sys.platform=='win32':locks.append(root/'scripts/requirements-windows.lock')
    seen=set()
    for lock in locks:
        lines=[line.strip() for line in lock.read_text(encoding='utf-8').splitlines() if line.strip() and not line.lstrip().startswith('#')]
        if not lines or any(not re.fullmatch(r'[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+',line) for line in lines):
            raise SystemExit('DEPENDENCY_LOCK_FORMAT_REJECTED')
        for line in lines:
            name=re.sub(r'[-_.]+','-',line.split('==')[0]).lower()
            if name in seen:raise SystemExit('DEPENDENCY_LOCK_DUPLICATE')
            seen.add(name)
    command=[sys.executable,'-m','pip','--disable-pip-version-check','--no-input']
    install=command+['install','--no-deps','--only-binary=:all:','--index-url','https://pypi.org/simple']
    for lock in locks:install.extend(['-r',str(lock)])
    environment=install_environment(os.environ)
    result=subprocess.run(install,cwd=root,env=environment).returncode
    if result:return result
    # Missing transitive/platform dependencies fail, never resolve unpinned extras.
    return subprocess.run(command+['check'],cwd=root,env=environment).returncode



if __name__=='__main__':
    raise SystemExit(main())
