"""Exercise a disposable guest session on the running local preview."""

from playwright.sync_api import sync_playwright, expect


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto("http://127.0.0.1:8000/")

        def ask(q, n):
            page.locator("#input").fill(q)
            page.locator("#send").click()
            articles = page.locator("article")
            expect(articles).to_have_count(n, timeout=15000)
            return articles.last

        for i, (question, count) in enumerate(
            [
                ("can you give me the hostel names", 29),
                ("can you give me the faculty names of IIIT Kottayam", 144),
                ("List all faculty names and their cabin locations and contacts", 144),
            ],
            1,
        ):
            article = ask(question, i)
            expect(article.locator(".person")).to_have_count(count)
            article.locator("input.filter").fill(
                "Anamudi" if i == 1 else "Ebin Deni Raj"
            )
            cards = article.locator(".person:visible")
            expect(cards.first).to_contain_text("Cabin · ")
            expect(cards.first).to_contain_text("@")
            assert 0 < cards.count() < count
            print(question, count, "cards, filtered to", cards.count())
        article = ask("what courses are offered in Mtech or Phd", 4)
        expect(article).to_contain_text("Digital Humanities")
        expect(article).to_contain_text("Machine Learning")
        expect(article.locator("details")).to_have_count(2)
        page.set_viewport_size({"width": 380, "height": 780})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.goto("http://127.0.0.1:8000/report.html")
        expect(page.locator("#ragas-scores section")).to_have_count(5)
        expect(page.locator("#ragas-page option")).to_have_count(217)
        page.select_option("#ragas-group", "direct")
        expect(page.locator("#ragas-count")).to_contain_text("97 questions")
        page.select_option("#ragas-page", "phd")
        expect(page.locator("#ragas-count")).to_contain_text("17 questions")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.locator('a[href="/coverage.html"]').click()
        expect(page.locator("#pages tr")).to_have_count(216)
        page.locator("#mode").select_option("direct")
        expect(page.locator("#pages tr")).to_have_count(6)
        page.locator("#filter").fill("faculty")
        expect(page.locator("#pages tr")).to_have_count(1)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not errors, errors
        print("Dual degree answer, citations, mobile width and coverage filters passed")
        browser.close()


if __name__ == "__main__":
    run()
