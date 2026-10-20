"""Retain pytest tmp_path without making backup or recovery copies."""
from pathlib import Path
import pytest
@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    factory=config._tmp_path_factory
    root=factory._given_basetemp
    if root is None or root.exists() or root.is_symlink():raise pytest.UsageError('CONT54 requires a new explicit basetemp')
    if factory._retention_policy!='all':raise pytest.UsageError('CONT54 requires pytest retention all')
    if not Path(root).resolve().is_relative_to('/workspace'):raise pytest.UsageError('Temp root must stay in workspace')
