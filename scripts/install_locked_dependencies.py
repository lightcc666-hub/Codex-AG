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
    lock=root/'requirements.lock'
    lines=[line.strip() for line in lock.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]
    if not lines or any(not re.fullmatch(r'[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+',line) for line in lines):
        raise SystemExit('DEPENDENCY_LOCK_FORMAT_REJECTED')
    return subprocess.run([sys.executable,'-m','pip','--disable-pip-version-check','--no-input',
        'install','--index-url','https://pypi.org/simple','-r',str(lock)],
        cwd=root,env=install_environment(os.environ)).returncode


if __name__=='__main__':
    raise SystemExit(main())
