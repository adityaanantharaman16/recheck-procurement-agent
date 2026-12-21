"""Record the running interface with a caption track and real Playwright interactions."""

import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

from data.seed import seed_database
from delivery.server import make_server

SIZE = {"width": 1440, "height": 1024}
OUT = Path("docs/recheck-walkthrough.mp4")
WRAPPER = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Recheck walkthrough</title>
<style>
@font-face{font-family:Inter;src:url(/sans.woff2)}
body{margin:0;overflow:hidden;background:#faf7f2;font:23px Inter,sans-serif}
iframe{width:100%;height:calc(100vh - 96px);display:block;border:0}
footer{position:relative;height:96px;display:flex;gap:34px;align-items:center;padding:0 34px;background:#241f1b;color:#fff9ee}
b{font-size:16px;text-transform:uppercase;letter-spacing:.11em;color:#efac8a;white-space:nowrap}
#pointer{width:24px;height:24px;background:#c3512b44;border:2px solid #a93e19;border-radius:50%;position:fixed;
pointer-events:none;transform:translate(-50%,-50%);display:none;transition: left .43s ease, top .43s ease}
#copy{line-height:1.4}
</style><iframe title="Recheck" src="/?scenario=S1&step=5"></iframe>
<footer><b></b><span id="copy"></span></footer><div id="pointer"></div></html>"""


def capture(origin, work, speed):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(
            viewport=SIZE,
            record_video_dir=work,
            record_video_size=SIZE,
            reduced_motion="reduce",
            locale="en-GB",
            timezone_id="UTC",
        )
        page = context.new_page()
        page.set_default_timeout(4500)
        page.route(
            origin + "/recording",
            lambda route: route.fulfill(content_type="text/html", body=WRAPPER),
        )
        page.goto(origin + "/recording")
        app = page.frame_locator("iframe")
        app.locator("#headline").wait_for()
        page.evaluate("document.fonts.ready")
        page.frames[1].evaluate("document.fonts.ready")
        t0 = time.monotonic()

        def cue(second, section, text):
            remaining = (second / speed) - (time.monotonic() - t0)
            if remaining > 0:
                time.sleep(remaining)
            page.evaluate(
                """([tag,message])=>{
                document.querySelector('footer b').textContent=tag;
                document.querySelector('#copy').textContent=message;
                document.querySelector('#pointer').style.display='none'
            }""",
                [section, text],
            )
            print(second, text, flush=True)

        def click(selector):
            target = app.locator(selector)
            target.wait_for()
            target.scroll_into_view_if_needed()
            box = target.bounding_box()
            page.evaluate(
                """r=>{const s=document.getElementById('pointer').style;
                s.left=(r.x+r.width/2)+'px';s.top=(r.y+r.height/2)+'px';s.display='block'}""",
                box,
            )
            time.sleep(0.45 / speed)
            target.click()
            time.sleep(0.20 / speed)
            page.evaluate("document.querySelector('#pointer').style.display='none'")

        def enter(case, step):
            page.frames[1].goto(f"{origin}/?scenario={case}&step={step}")
            app.locator("#headline").wait_for()

        supplier = "01  /  Supplier call"
        launch = "02  /  Launch meeting"
        cue(
            0,
            supplier,
            "A buyer has a 10:00 call about a €2,200 price difference. Is the call still necessary?",
        )
        cue(6, supplier, "On 1 December the supplier billed 2,000 kg of vanillin at €14.20 per kg.")
        click(".doc-id button")
        cue(
            12,
            supplier,
            "Contract C-207 sets the price at €13.10 per kg. That explains the original advice to call.",
        )
        click("dialog .close")
        click('.source[data-doc="C-207"]')
        cue(20, supplier, "Move the clock forward to 07:30 on the morning of the call.")
        click("dialog .close")
        click("#next")
        app.get_by_role("heading", name="You can skip the 10:00 call.").wait_for()
        cue(
            26,
            supplier,
            "Credit memo CM-0311 arrives. The €2,200 credit applies to the exact invoice line behind the advice.",
        )
        click(".reference")
        cue(
            34,
            supplier,
            "The credit removes €1.10 per kg. The effective price now matches the contract.",
        )
        click("dialog .close")
        cue(
            41,
            supplier,
            "The call is in two and a half hours. Waiting for Monday’s digest would be too late.",
        )
        click('[data-vote="yes"]')
        cue(
            47,
            supplier,
            "The audit log connects the original recommendation to the change in evidence and the alert.",
        )
        click('nav [data-view="audit"]')
        app.locator(".entries li").last.scroll_into_view_if_needed()
        cue(
            54,
            "When to pause",
            "Remove the invoice reference and the same credit becomes a question. The price stays unchanged.",
        )
        enter("S3", 6)
        cue(
            62,
            launch,
            "A second decision faces the same problem. Germany leads a product launch forecast by 1,000 units.",
        )
        enter("S10", 4)
        cue(70, launch, "France’s original forecast was 11,000 units. Germany’s was 12,000.")
        click('.source[data-doc="EST-FR-1"]')
        cue(77, launch, "One day before the launch meeting, a revised estimate arrives.")
        click("dialog .close")
        click("#next")
        app.get_by_role("heading", name="Launch in France first.").wait_for()
        cue(
            83,
            launch,
            "France now leads by 800 units. Recheck flags the change before the meeting.",
        )
        cue(
            90,
            "Weekly digest",
            "A material cost change can wait when the action stays the same. The digest groups these updates.",
        )
        click('nav [data-view="audit"]')
        click('button[data-view="digest"]')
        cue(
            98,
            "Cost drivers",
            "A flat average can hide a new cost driver. Ethyl maltol now accounts for most of the spend.",
        )
        enter("S11", 4)
        cue(
            106,
            "Evaluation",
            "Replay all twelve examples against hand-checked figures, decisions and urgency labels.",
        )
        click('nav [data-view="evaluations"]')
        app.locator(".evaluation").wait_for()
        cue(
            113,
            "Evaluation",
            "These results test local rules on synthetic data. A separate opt-in run measures Claude’s behaviour.",
        )
        app.locator(".evaluation h2").first.scroll_into_view_if_needed()
        time.sleep(max(0, 120 / speed - (time.monotonic() - t0)))
        video = page.video
        context.close()
        source = video.path()
        browser.close()
        return source


def main():
    speed = float(os.getenv("RECHECK_PREVIEW_SPEED", "1"))
    out = OUT if speed == 1 else Path(".local/preview.mp4")
    out.parent.mkdir(exist_ok=True)
    with TemporaryDirectory() as folder:
        work = Path(folder)
        db = work / "recording.sqlite3"
        seed_database(db)
        with make_server(db, 0, work / "results") as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                source = capture(f"http://127.0.0.1:{server.server_port}", work, speed)
            finally:
                server.shutdown()
                thread.join()
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(source),
                "-an",
                "-vf",
                "tpad=stop_mode=clone:stop_duration=1",
                "-t",
                str(120 / speed),
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(out),
            ],
            check=True,
        )
        print(out)


if __name__ == "__main__":
    main()
