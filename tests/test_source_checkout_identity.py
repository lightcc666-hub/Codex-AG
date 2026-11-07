"""Local self-authored Git fixtures; no network, real accounts or old data."""
import hashlib
import os
from pathlib import Path
import subprocess

import pytest

from apps.api import quant


def git(root,*args):
    environment={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.check_output(['git','-c','gc.auto=0','-c','maintenance.auto=false',
        '-c','user.name=Synthetic Test','-c','user.email=synthetic@example.invalid',
        '-c','commit.gpgsign=false','-C',str(root),*args],env=environment,stderr=subprocess.DEVNULL).decode().strip()


def repository(root):
    root.mkdir();(root/'marker.txt').write_text('self-authored identity fixture')
    git(root,'init','--template=');git(root,'add','marker.txt');git(root,'commit','-m','synthetic fixture')
    return git(root,'rev-parse','HEAD')


def point_to(monkeypatch,root):
    path=root/'apps/api/quant.py';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('# self-authored source identity probe only\n')
    monkeypatch.setattr(quant,'__file__',str(path))
    return path


def test_distribution_inside_foreign_parent_repo_does_not_claim_its_head(tmp_path,monkeypatch):
    parent=tmp_path/'parent';ancestor=repository(parent)
    delivered=parent/'delivered research 中文';module=point_to(monkeypatch,delivered)
    assert git(delivered,'rev-parse','HEAD')==ancestor  # Actual Git reproducer.
    identity=quant._source_identity()
    assert identity['code_commit'] is None
    assert identity['code_modules']['quant.py']==hashlib.sha256(module.read_bytes()).hexdigest()


def test_exact_checkout_head_does_not_claim_worktree_cleanliness(tmp_path,monkeypatch):
    root=tmp_path/'own';expected=repository(root);module=point_to(monkeypatch,root)
    initial=quant._source_identity()
    assert initial['code_commit']==expected
    module.write_text('# changed self-authored file, not committed\n')
    changed=quant._source_identity()
    assert changed['code_commit']==expected and changed['code_sha256']!=initial['code_sha256']


def test_real_linked_worktree_is_recognized(tmp_path,monkeypatch):
    parent=tmp_path/'origin';expected=repository(parent);worktree=tmp_path/'linked 中文'
    git(parent,'worktree','add','--detach',str(worktree),'HEAD')
    assert (worktree/'.git').is_file()
    point_to(monkeypatch,worktree)
    assert quant._source_identity()['code_commit']==expected


def test_git_environment_cannot_redirect_identity_and_is_not_mutated(tmp_path,monkeypatch):
    root=tmp_path/'own';expected=repository(root)
    other=tmp_path/'foreign';repository(other)
    git(other,'commit','--allow-empty','-m','different synthetic revision')
    wrong=git(other,'rev-parse','HEAD');assert wrong!=expected
    point_to(monkeypatch,root)
    settings={'GIT_DIR':str(other/'.git'),'GIT_WORK_TREE':str(other),'GIT_CONFIG_COUNT':'1',
              'GIT_CONFIG_KEY_0':'core.bare','GIT_CONFIG_VALUE_0':'true'}
    for key,value in settings.items():monkeypatch.setenv(key,value)
    assert quant._source_identity()['code_commit']==expected
    assert all(os.environ[key]==value for key,value in settings.items())


@pytest.mark.parametrize('fault',['missing','failed','timeout'])
def test_unavailable_git_keeps_module_hashes_and_unknown_commit(tmp_path,monkeypatch,fault):
    point_to(monkeypatch,tmp_path)
    def unavailable(*args,**kwargs):
        if fault=='missing':raise FileNotFoundError('PRIVATE_PATH')
        if fault=='failed':raise subprocess.CalledProcessError(128,['git'])
        raise subprocess.TimeoutExpired(['git'],2)
    monkeypatch.setattr(quant.subprocess,'check_output',unavailable)
    identity=quant._source_identity()
    assert identity['code_commit'] is None and identity['code_modules']['quant.py']
