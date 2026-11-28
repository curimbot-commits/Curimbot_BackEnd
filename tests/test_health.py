"""El health check dice desde cuándo corre el proceso: así se sabe si ya se desplegó un push."""

from datetime import datetime, timezone


def test_health_reports_when_the_process_started(client):
    body = client.get("/health").json()
    started = datetime.fromisoformat(body["started_at"])
    assert started.tzinfo is not None and started <= datetime.now(timezone.utc)
