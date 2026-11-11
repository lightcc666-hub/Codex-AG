import uuid
import pytest
from fastapi.testclient import TestClient

@pytest.fixture
def app(tmp_path, monkeypatch):
    # Importing main is explicit startup; bind it before its module-level app.
    monkeypatch.setenv('ASHARE_VAR_DIR', str(tmp_path))
    from apps.api.main import create_app
    return create_app(tmp_path)

@pytest.fixture
def client(app):
    with TestClient(app) as c:
        c.headers['Authorization']='Bearer '+app.state.tokens['owner']
        yield c

@pytest.fixture
def idem():
    return {'Idempotency-Key':str(uuid.uuid4())}
