"""Live smoke test against the local preview and local Langfuse, using a fresh guest."""

import re
import time
import httpx
from dotenv import dotenv_values
from playwright.sync_api import sync_playwright, expect
from scripts.langfuse_local import APP, BASE


def run():
    keys = dotenv_values(APP, interpolate=False)
    q = "Which M.Tech programmes are available?"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        tab = browser.new_page()
        tab.set_default_timeout(12000)
        tab.goto("http://127.0.0.1:8000/")
        tab.locator("#input").fill(q)
        tab.locator("#send").click()
        link = tab.get_by_role("link", name="View trace", exact=False)
        expect(link).to_be_visible(timeout=16000)
        url = link.get_attribute("href")
        assert re.fullmatch(
            re.escape(BASE) + "/project/campusbot/traces/[a-f0-9]{32}", url
        )
        ref = url.rsplit("/", 1)[-1]
        tab.get_by_role("button", name="Helpful", exact=True).click()
        expect(tab.get_by_text("Feedback saved")).to_be_visible()
        tab.reload()
        tab.locator("#sessions").get_by_role("button", name=q, exact=True).click()
        expect(link).to_have_attribute("href", url)
        with tab.expect_popup() as opened:
            link.click()
        trace = opened.value
        expect(
            trace.get_by_text("You do not have access to this trace.")
        ).to_be_visible(timeout=16000)
        trace.get_by_text("Sign In", exact=True).click()
        trace.wait_for_url("**/auth/sign-in**", timeout=16000)
        expect(trace.locator("input[type=password]")).to_be_visible()
        print("Saved chat reopens with the same protected trace link.")
        tab.goto("http://127.0.0.1:8000/report.html")
        guide = tab.locator("#trace-guide")
        expect(guide).to_be_visible()
        expect(guide.get_by_role("link", name="Open all traces")).to_have_attribute(
            "href", BASE + "/project/campusbot/traces"
        )
        for width in (360, 1024, 1440):
            tab.set_viewport_size({"width": width, "height": 800})
            labels = guide.locator("b")
            expect(labels.first).to_be_visible()
            for label in labels.all():
                expect(label).to_have_css("display", "inline")
            assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print("Trace guide labels and layout verified on mobile and desktop.")
        browser.close()
    with httpx.Client(
        base_url=BASE,
        trust_env=False,
        timeout=10,
        auth=(keys["LF_PUBLIC"], keys["LF_SECRET"]),
    ) as client:
        for _ in range(25):
            res = client.get(
                "/api/public/v2/observations",
                params={"traceId": ref, "fields": "core,basic,io,metadata"},
            )
            res.raise_for_status()
            scores = client.get("/api/public/v3/scores", params={"traceId": ref})
            scores.raise_for_status()
            rows = {
                item["name"]: item
                for item in res.json()["data"]
                if item["traceId"] == ref
            }
            if len(rows) == 3 and any(
                x["name"] == "helpful" and x["value"] is True
                for x in scores.json()["data"]
            ):
                assert q in str(rows["CampusBot question"]["input"])
                assert "mtech.iiitkottayam.ac.in" in str(rows["Retrieval"]["output"])
                assert "Machine Learning" in str(rows["Generation"]["output"])
                print(
                    "Verified receipt of question, retrieval, generation and feedback in Langfuse."
                )
                return
            time.sleep(2)
    raise RuntimeError("Missing trace or feedback in Langfuse")


if __name__ == "__main__":
    run()
