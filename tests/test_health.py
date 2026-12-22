"""Health endpoint tests for all FastAPI services."""

import pytest
from fastapi.testclient import TestClient

from services.control_plane.app.main import app as control_plane_app
from services.eval_runner.app.main import app as eval_runner_app
from services.gateway.app.main import app as gateway_app
from services.refund_agent.app.main import app as refund_agent_app
from services.trace_worker.app.main import app as trace_worker_app


@pytest.mark.parametrize(
    ("app", "expected_service"),
    [
        (gateway_app, "gateway"),
        (control_plane_app, "control-plane"),
        (trace_worker_app, "trace-worker"),
        (eval_runner_app, "eval-runner"),
        (refund_agent_app, "refund-agent"),
    ],
)
def test_liveness_health_endpoint(app, expected_service: str) -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": expected_service}
