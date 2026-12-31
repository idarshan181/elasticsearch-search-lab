"""Helpers shared by the API tests and the integration tests."""
import time


def run_to_the_end(client, **body):
    """Start, then read WebSocket frames (no polling) until the run ends."""
    with client.websocket_connect("/ws/indexing") as ws:
        ws.receive_json()
        r = client.post("/api/index/start", json={"batch_size": 500, **body})
        assert r.status_code == 200, r.text
        while (frame := ws.receive_json())["status"] not in ("completed", "error"):
            pass
    return frame


def wait_status(client, *wanted, timeout=60):
    """Poll progress until the status is one of `wanted`; fail on a deadline or a different end state."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = client.get("/api/index/progress").json()
        if snap["status"] in wanted:
            return snap
        assert snap["status"] not in ("completed", "error", "idle"), f"run ended as {snap['status']}"
        time.sleep(0.02)
    raise AssertionError(f"status never became {wanted}")
