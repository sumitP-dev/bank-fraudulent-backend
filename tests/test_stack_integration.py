import os

import httpx
import pytest

pytestmark = pytest.mark.integration


def test_running_stack_is_healthy():
    port = os.environ.get("API_PORT", "8000")
    response = httpx.get(f"http://127.0.0.1:{port}/health", timeout=10)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}
