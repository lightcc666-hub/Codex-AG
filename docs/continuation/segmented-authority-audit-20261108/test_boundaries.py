"""Current real API refuses an unsupported authority switch; no production edits."""
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'tests'))
import pytest
from apps.api import shadow_result_archive as archive
from apps.api.core import database
from tests.test_shadow_result_archive import managed, base
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import post


def test_unimplemented_authority_mode_not_registered(managed, tmp_path):
    client, app, f = managed; failures = []
    for change in ({'result_archive_check':'SEGMENTED_AUTHORITY_V1'},
                   {'input_capture':'FROZEN_SEGMENTED_AUTHORITY_V1'},
                   {'result_storage':'SEGMENTED_AUTHORITY_V1'}):
        result = post(client, '/shadow-strategies', {**f['config'],**change})
        assert result.status_code == 422, result.text
        failures.append({'option':change,'http_status':result.status_code})
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0] == 0
        assert archive.capacity(c)['records'] == 0
    (tmp_path/'blocked_modes.json').write_text(json.dumps(failures,indent=2))


def test_valid_audit_copy_is_not_inline_authority_fallback(managed, tmp_path):
    from tests.test_shadow_result_archive import test_valid_audit_copy_is_not_inline_authority_fallback as actual
    actual(managed, tmp_path)
