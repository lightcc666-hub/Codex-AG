"""Daily shadow authority stays separate from research workers and promotion."""
import pytest
from apps.api.security import permitted

@pytest.mark.parametrize('path',['/shadow-accounts','/shadow-strategies','/shadow-observations','/shadow-runs','/shadow-reports','/shadow-reviews','/shadow-accounts/a/pause','/shadow-accounts/a/resume','/shadow-accounts/a/schedule','/shadow-strategies/v/report-policy','/report-policies','/reports','/runtime/resume'])
def test_only_owner_can_mutate_daily_shadow(path):
    assert permitted('owner','POST',path)
    for role in ('researcher','viewer','research_worker','library_worker','evaluator'):
        assert not permitted(role,'POST',path), (role,path)

@pytest.mark.parametrize('path',['/daily-runs/r','/shadow-accounts/a/health','/shadow-accounts/a/events','/shadow-reports/r','/shadow-reviews/r'])
def test_viewer_can_inspect_but_worker_cannot_access_shadow(path):
    assert permitted('viewer','GET',path)
    assert not permitted('research_worker','GET',path)
    assert not permitted('library_worker','GET',path)
