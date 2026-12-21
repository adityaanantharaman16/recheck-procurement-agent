"""Exercise Recheck against a fresh loopback server using headless Chromium."""

from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import Page, expect, sync_playwright

from data.seed import seed_database
from delivery.server import make_server

# Hand checks against the visible UI, independent of the replay API.
CASES = {
    "S1": ("Notify now", "€13.10"),
    "S2": ("Next digest", "€13.70"),
    "S3": ("Needs confirmation", "No invoice line reference"),
    "S4": ("No recheck", "Line 2"),
    "S5": ("Duplicate delivery", "on file"),
    "S6": ("Next digest", "€13.40"),
    "S7": ("Log only", "€14.18"),
    "S8": ("Notify now", "6.0%"),
    "S9": ("Log only", "11,110"),
    "S10": ("Notify now", "12,800"),
    "S11": ("Log only", "Ethyl maltol"),
    "S12": ("Next digest", "€13.50"),
}


@contextmanager
def local_app():
    with TemporaryDirectory(prefix="recheck-browser-") as folder:
        db = Path(folder) / "browser.sqlite3"
        seed_database(db)
        with make_server(db, 0, Path(folder) / "reports") as server:
            worker = Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
            )
            worker.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}/"
            finally:
                server.shutdown()
                worker.join(timeout=5)


def fits(page: Page):
    """Tall documents can scroll vertically. Nothing should need a sideways pan."""
    width, content, dialog = page.evaluate("""() => {
        const root = document.documentElement, modal = document.querySelector('dialog[open]');
        return [root.clientWidth, root.scrollWidth, modal ? modal.scrollWidth - modal.clientWidth : 0];
    }""")
    assert content <= width <= page.viewport_size["width"] and dialog <= 1, (
        page.url,
        width,
        content,
        dialog,
    )


def ready(page: Page, scenario: str, step: int | None = None):
    expect(page).to_have_title(f"Replay · {scenario} · Recheck")
    expect(page.locator("#main")).to_have_attribute("aria-busy", "false")
    expect(page.locator("#scenario")).to_have_value(scenario)
    slider = page.get_by_role("slider", name="Replay event")
    wanted = str(step) if step else slider.get_attribute("max")
    expect(slider).to_have_value(wanted)
    expect(page.locator("#headline")).to_be_visible()
    fits(page)


def sources_and_feedback(page: Page, useful: bool):
    expect(page.locator("#clock")).to_have_attribute("datetime", "2026-12-04T07:30:00Z")
    expect(page.locator("#headline")).to_contain_text("skip the 10:00 call")
    expect(page.locator(".change")).to_contain_text("€14.20")
    expect(page.locator(".change")).to_contain_text("€13.10")
    expect(page.locator(".why")).to_contain_text("Monday")
    expect(page.locator(".document img")).to_be_visible()
    assert page.locator(".document img").evaluate(
        "image => image.decode().then(() => image.naturalWidth > 0)"
    )
    credit = page.locator(".message").get_by_role("button", name="CM-0311")
    credit.click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_have_accessible_name("CM-0311")
    expect(dialog).to_contain_text("€2,200")
    fits(page)
    dialog.locator('[data-doc="INV-1042"]').click()
    expect(dialog).to_have_accessible_name("INV-1042")
    expect(dialog).to_contain_text("€14.20/kg")
    dialog.locator('[data-doc="PO-806"]').click()
    expect(dialog).to_have_accessible_name("PO-806")
    expect(dialog).to_contain_text("€13.10/kg")
    fits(page)
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(credit).to_be_focused()
    vote = page.get_by_role("button", name="Useful" if useful else "Not useful", exact=True)
    if page.viewport_size["width"] < 700:
        vote.tap()
    else:
        vote.click()
    expect(page.locator(".feedback")).to_contain_text("Feedback saved")
    expect(vote).to_have_attribute("aria-pressed", "true")
    page.reload()
    ready(page, "S1")
    expect(vote).to_have_attribute("aria-pressed", "true")


def timeline(page: Page):
    main = page.get_by_role("main")
    main.press("ArrowLeft")
    ready(page, "S1", 5)
    expect(main).not_to_contain_text("CM-0311")
    expect(main).to_contain_text("8.4%")
    expect(page.locator(".feedback")).to_have_count(0)
    page.get_by_role("link", name="Audit log").click()
    expect(page.locator(".entries li")).to_have_count(5)
    expect(main).not_to_contain_text("CM-0311")
    page.get_by_role("button", name="Replay event 4", exact=True).click()
    ready(page, "S1", 4)
    main.press("ArrowRight")
    ready(page, "S1", 5)
    main.press("End")
    ready(page, "S1")
    page.locator("#restart").click()
    ready(page, "S1", 1)
    expect(page.locator("#prev")).to_be_disabled()
    main.press("Space")
    ready(page, "S1", 2)
    expect(page.get_by_role("button", name="Pause replay")).to_be_visible()
    page.clock.fast_forward(4000)
    ready(page, "S1", 3)
    page.get_by_role("button", name="Pause replay").click()
    page.clock.fast_forward(5000)
    ready(page, "S1", 3)
    page.get_by_role("slider").press("End")
    ready(page, "S1")
    expect(page.locator("#next")).to_be_disabled()


def audit_and_report(page: Page, useful: bool):
    page.get_by_role("link", name="Audit log").click()
    entries = page.locator(".entries li")
    expect(entries).to_have_count(8)
    expect(entries.last).to_contain_text("CM-0311")
    fits(page)
    page.get_by_role("button", name="Weekly digest").click()
    expect(page.get_by_role("heading", name="Weekly digest")).to_be_visible()
    expect(entries).to_have_count(3)
    for case in ("S2", "S6", "S12"):
        expect(page.get_by_role("button", name=f"Replay {case}", exact=True)).to_be_visible()
    fits(page)
    page.get_by_role("button", name="Replay S2", exact=True).click()
    ready(page, "S2")
    page.get_by_role("link", name="Evaluations").click()
    expect(page.locator(".evaluation")).to_contain_text("12 of 12 scenarios passed")
    expect(page.locator(".evaluation")).to_contain_text("15 of 15")
    expect(page.locator(".case-results tbody tr")).to_have_count(12)
    fits(page)
    rerun = page.get_by_role("button", name="Run again")
    with page.expect_response(
        lambda r: r.url.endswith("/api/evaluations") and r.request.method == "POST"
    ) as response:
        rerun.click()
    report = response.value.json()
    assert report["passed"] and report["mode"] == "offline"
    assert [entry["useful"] for entry in report["feedback"]] == [useful]
    expect(rerun).to_be_enabled()
    page.locator('.case-results [data-jump="S10"]').click()
    ready(page, "S10")
    expect(page.locator("#headline")).to_contain_text("France")
    page.locator("#prev").click()
    ready(page, "S10", 4)
    expect(page.locator("#headline")).to_contain_text("Germany")
    expect(page.locator("#main")).not_to_contain_text("EST-FR-2")


def check_all(page: Page):
    choices = page.get_by_role("combobox", name="Scenario")
    expect(choices.locator("option")).to_have_count(len(CASES))
    for case, (decision, evidence) in CASES.items():
        choices.select_option(case)
        ready(page, case)
        expect(page.locator(".flag-label")).to_contain_text(decision)
        expect(page.locator("#main")).to_contain_text(evidence)
        shows_feedback = decision in {"Notify now", "Needs confirmation", "Next digest"}
        expect(page.locator(".feedback")).to_have_count(int(shows_feedback))
        # Walk back through every earlier event, including the long document names
        # and original advice that disappear from the final screen.
        last = int(page.locator("#step").input_value())
        clock = page.locator("#clock")
        previous = clock.get_attribute("datetime")
        for step in range(last - 1, 0, -1):
            page.get_by_role("main").press("ArrowLeft")
            ready(page, case, step)
            current = clock.get_attribute("datetime")
            assert current < previous, (case, step, current, previous)
            previous = current
            expect(page.locator(".feedback")).to_have_count(0)
        expect(page.locator("#prev")).to_be_disabled()
        expect(page.locator("#next")).to_be_enabled()


def recover(page: Page):
    page.route(
        "**/api/replay*",
        lambda route: route.fulfill(status=503, json={"error": "Temporary interruption."}),
        times=1,
    )
    page.locator("#scenario").select_option("S1")
    expect(page.get_by_role("alert")).to_contain_text("Temporary interruption.")
    page.get_by_role("button", name="Try again").click()
    ready(page, "S1")
    expect(page.get_by_role("alert")).to_have_count(0)


def main():
    with local_app() as url, sync_playwright() as client:
        browser = client.chromium.launch(headless=True)
        try:
            for i, (width, height) in enumerate([(1440, 900), (375, 812), (320, 640)]):
                phone = width < 700
                page = browser.new_page(
                    viewport={"width": width, "height": height},
                    is_mobile=phone,
                    has_touch=phone,
                    timezone_id="America/New_York",
                )
                page.set_default_timeout(5000)
                errors = []
                page.on("pageerror", lambda error, messages=errors: messages.append(str(error)))
                page.clock.install()
                page.goto(url)
                ready(page, "S1")
                page.evaluate("document.fonts.ready")
                sources_and_feedback(page, i % 2 == 0)
                timeline(page)
                audit_and_report(page, i % 2 == 0)
                check_all(page)
                recover(page)
                assert not errors, errors
                page.close()
                print(
                    f"Passed at {width} × {height}: all replay steps, sources, feedback, playback, audit, evaluation and retry."
                )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
