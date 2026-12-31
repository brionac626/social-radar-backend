from pathlib import Path
from unittest.mock import AsyncMock

import jsonschema
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1 import health
from app.core.config import Settings
from app.main import create_app


def test_api(monkeypatch):
    monkeypatch.setenv("DATABASE_PASSWORD", "fixture_only")
    probe = AsyncMock(side_effect=[True, OSError("fixture_only"), False, True])
    monkeypatch.setattr(health, "database_ready", probe)
    schemas = yaml.safe_load(Path("specs/api.yaml").read_text())["components"][
        "schemas"
    ]
    with TestClient(create_app()) as c:
        for status in (200, 503, 503, 200):
            r = c.get("/api/v1/health", headers={"Origin": "https://example.org"})
            assert r.status_code == status and r.headers["x-request-id"]
            assert "access-control-allow-origin" not in r.headers
            assert "fixture_only" not in r.text
            jsonschema.validate(
                r.json(), schemas["getHealth" if status == 200 else "Error"]
            )
        assert c.post("/api/v1/health").json()["code"] == "METHOD_NOT_ALLOWED"
        assert c.get("/missing").json()["code"] == "NOT_FOUND"


def test_missing_password(monkeypatch):
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
