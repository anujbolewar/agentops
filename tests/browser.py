import os
from pathlib import Path

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
    page = b.new_page(viewport={"width": 1360, "height": 930})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:8181")
    page.wait_for_selector('#live:text("Live")')
    page.click("#access")
    page.fill("#key", "invalid")
    page.click("#login button")
    page.wait_for_selector('#error:text("Invalid key")')
    page.fill("#key", Path(".api.env").read_text().splitlines()[0].split("=", 1)[1])
    page.click("#login button")
    page.wait_for_selector("#access:text('Disconnect')")
    for w in [390, 1360]:
        page.set_viewport_size({"width": w, "height": 900})
        assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.click("#new")
    page.fill(
        "#prompt",
        "The checkout service timed out when the pool reached 80 connections. Which metrics will distinguish pool saturation from upstream latency?",
    )
    page.click("#create button")
    page.wait_for_selector('#detail small:text("Advice")', timeout=120000)
    if page.locator("#mode").inner_text() == "Model mode":
        assert "Demo playbook" not in page.locator("#detail").inner_text()
        assert "Engine" in page.locator("#detail").inner_text()
    print(page.locator("#detail").inner_text())
    page.click("#close")
    page.click("#access")
    assert page.locator("#rows button").count() == 0
    assert not errors, errors
    print("Browser checks passed")

    page.goto("http://127.0.0.1:8181/demo")
    page.route("**/demo/runs", lambda route: route.abort())
    page.click("#go")
    page.wait_for_selector("#reason:has-text('unavailable')")
    page.click("#go")
    assert page.locator("#go").inner_text() == "Resume replay"
    page.click("#go")
    page.wait_for_selector("#status:has-text('Recovered on attempt two')")
    page.unroute("**/demo/runs")
    page.route(
        "**/demo/runs",
        lambda route: route.fulfill(json={"id": "example", "shared": True}),
    )
    page.route(
        "**/demo/runs/example",
        lambda route: route.fulfill(
            json={
                "status": "succeeded",
                "engine": "test",
                "advice": "Check queue age.",
                "seconds": 1.2,
                "finished": "2026-01-01T00:00:00Z",
            }
        ),
    )
    page.click("#other")
    page.wait_for_selector("#answer:has-text('Check queue age')")
    assert page.locator("#badge").inner_text().lower() == "shared result"
    for width in [360, 1280]:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.body.scrollWidth<=innerWidth")
    assert not errors, errors
    print("Public example, mobile layout and disconnected replay passed")
