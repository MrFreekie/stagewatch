"""Every admin route refuses a request that has no admin session.

The list of routes is read from the app itself, so a route added later without the admin check fails
here without anyone having to remember to add a test for it."""
import re

import pytest
from fastapi.testclient import TestClient

from stagewatch.core.hub import Hub
from stagewatch.web.server import create_app

# The only admin routes that may be reached without a session: first-time PIN set-up and the PIN screens.
OPEN = {("POST", "/api/admin/setup"), ("POST", "/api/admin/login"), ("POST", "/api/admin/logout")}


@pytest.fixture
def app_and_client(tmp_path):
    app = create_app(Hub(tmp_path, emulate=True))
    with TestClient(app, base_url="http://localhost") as c:
        yield app, c


def test_every_admin_route_refuses_without_a_session(app_and_client):
    app, c = app_and_client
    bad, checked = [], 0
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/admin"):
            continue
        for method in sorted(route.methods - {"HEAD"}):
            if (method, path) in OPEN:
                continue
            resp = c.request(method, re.sub(r"\{[^}]+\}", "1", path), json={})
            checked += 1
            if resp.status_code != 401:
                bad.append((method, path, resp.status_code))
    assert checked > 100, checked   # the walk really found the admin routes
    assert not bad, bad
