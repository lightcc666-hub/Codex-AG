"""Unsupported consumers must reject FeatureSet rather than silently drop it."""
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from apps.api.model_config import DraftCreate, parse_input
from apps.api.walkforward_research import ModelSpec
from apps.api.security import permitted


@pytest.mark.parametrize('value', [None, '', 'pf_feature_set_' + 'a' * 24])
def test_walkforward_nested_model_rejects_feature_set(value):
    with pytest.raises(ValidationError) as error:
        ModelSpec.model_validate(dict(factors=['momentum'], lookback=5, horizon=1,
                                      candidate_alphas=[1.0], feature_set_version_id=value))
    assert any(e['type'] == 'extra_forbidden' and e['loc'] == ('feature_set_version_id',)
               for e in error.value.errors())


def test_published_model_configuration_cannot_smuggle_feature_set():
    with pytest.raises(ValidationError):
        DraftCreate.model_validate(dict(name='unsupported', feature_set_version_id='pf_feature_set_' + 'a' * 24))
    with pytest.raises(HTTPException) as error:
        parse_input(dict(factors='momentum', lookback='5', horizon='1', candidate_alphas='1',
                         max_rows='20000', max_seconds='30', feature_set_version_id='pf_feature_set_' + 'a' * 24))
    assert error.value.detail['code'] == 'CONFIG_FIELDS'


@pytest.mark.parametrize('path', ['/research/features/preview', '/research/features',
                                '/research/feature-sets', '/research/feature-sets/example/withdraw'])
@pytest.mark.parametrize('role', ['viewer', 'research_worker', 'evaluator', 'library_worker'])
def test_feature_definition_writes_not_available_to_readonly_or_worker_roles(role, path):
    assert not permitted(role, 'POST', path)
    assert permitted('owner', 'POST', path)
    assert permitted('researcher', 'POST', path)
