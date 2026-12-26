"""Dark is the default look whatever the device says (dark venue review, finding A1)."""
import pytest


@pytest.mark.parametrize("scheme", ["light", "dark", "no-preference"])
@pytest.mark.parametrize("path", ["/d/wall", "/d/foh", "/d/phone"])
def test_dashboards_are_dark_whatever_the_device_says(browser, base_url, scheme, path):
    ctx = browser.new_context(color_scheme=scheme, viewport={"width": 1280, "height": 800})
    try:
        page = ctx.new_page()
        page.goto(base_url + path)
        page.wait_for_timeout(1500)
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
        r, g, b = page.evaluate("getComputedStyle(document.body).backgroundColor.match(/\\d+/g).map(Number)")[:3]
        assert max(r, g, b) < 60, (r, g, b)
    finally:
        ctx.close()


def test_device_setting_and_the_day_tap(browser, base_url):
    import json
    import urllib.request
    # A dashboard set to "device" follows a light device; a Day/Night tap in that browser wins.
    from .conftest import PIN
    ctx = browser.new_context(color_scheme="light", viewport={"width": 1280, "height": 800})
    try:
        api = ctx.request
        assert api.post(base_url + "/api/admin/login", data=json.dumps({"pin": PIN}),
                        headers={"Content-Type": "application/json", "Origin": base_url}).ok
        rows = json.loads(urllib.request.urlopen(base_url + "/api/info").read())["dashboards"]
        rows[1]["theme"] = "device"
        assert api.put(base_url + "/api/admin/dashboards", data=json.dumps(rows),
                       headers={"Content-Type": "application/json", "Origin": base_url}).ok
        page = ctx.new_page()
        page.goto(base_url + "/d/" + rows[1]["slug"])
        page.wait_for_timeout(1500)
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "device"
        assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(243, 245, 249)"
        page.click("#theme-toggle")      # tap: Night
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
        page.reload()
        page.wait_for_timeout(1500)
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"   # remembered
    finally:
        ctx.close()
