import uuid
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app

@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path)

@pytest.fixture
def client(app):
    with TestClient(app) as c:
        c.headers['Authorization']='Bearer '+app.state.tokens['owner']
        yield c

@pytest.fixture
def idem():
    return {'Idempotency-Key':str(uuid.uuid4())}
