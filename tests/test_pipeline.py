import re

import pytest

from scraper import run_scrape
from scraper.errors import AuthError, FetchError, LLMError, QuotaError
from scraper.settings import MODELS, Settings, load_settings, save_settings


def fields(*names):
    kinds = {"email": "email", "phone": "phone", "link": "url"}
    return [{"name": n, "kind": kinds.get(n, "text"), "description": n} for n in names]


def link_numbers(prompt, *labels):
    return [int(re.search(rf"^(\d+)\. {label} ->", prompt, re.M).group(1)) for label in labels]


def by_page(prompt):
    return re.findall(r'<page number="(\d+)" url="([^"]*)".*?>\n(.*?)\n</page>', prompt, re.S)


def item_rows(prompt):
    return {"rows": [
        {"item": i, "price": p, "page_no": int(n)}
        for n, _, text in by_page(prompt) for i, p in re.findall(r"(Item \d+) costs (Rs \d+)", text)
    ]}


def scrape(site, intent="items and prices", path="/", **kw):
    return run_scrape(load_settings(), site.url + path, intent, **kw)


def items(start, count):
    return "".join(f"<li>Item {i} costs Rs {i}</li>" for i in range(start, start + count))


def test_columns_follow_the_request(site, gemini):
    site.add("/", "<li>Engineer, 12 LPA, Hyderabad</li>")
    gemini.plan = lambda p: {"record": "job", "fields": fields("title", "salary", "city"), "follow": []}
    gemini.extract = lambda p: {"rows": [{"title": "Engineer", "salary": "12 LPA", "city": "Hyderabad", "page_no": 1}]}
    result = scrape(site, "job titles, salaries and cities")
    assert result.columns == ["title", "salary", "city", "source_url"]
    assert result.rows == [{"title": "Engineer", "salary": "12 LPA", "city": "Hyderabad", "source_url": site.url + "/"}]


def test_javascript_content_is_rendered(site, gemini):
    site.add("/", "<div id=a></div><script>setTimeout(()=>{a.textContent='Item 7 costs Rs 7'},700)</script>")
    gemini.extract = item_rows
    assert scrape(site, columns="item, price").rows[0]["price"] == "Rs 7"


def test_lazy_loading_is_scrolled(site, gemini):
    site.add("/", """<body><ul id=u></ul><script>
      let n=0; const add=()=>{for(let i=0;i<20;i++){n++;u.insertAdjacentHTML('beforeend',
      `<li style="height:90px">Item ${n} costs Rs ${n}</li>`)}}; add();
      onscroll=()=>{if(n<80&&innerHeight+scrollY>=document.body.scrollHeight-50)add()}</script></body>""")
    gemini.extract = item_rows
    assert len(scrape(site, columns="item, price").rows) == 80


def test_pagination_and_page_limit(site, gemini):
    for n in range(1, 6):
        nxt = f'<a href="/?p={n + 1}">Next</a>' if n < 5 else ""
        site.add("/" if n == 1 else f"/?p={n}", f"<ul>{items(n * 10, 10)}</ul>{nxt}")
    gemini.extract = item_rows
    result = scrape(site, columns="item, price", max_pages=10)
    assert len(result.pages) == 5 and len(result.rows) == 50
    assert result.rows[-1]["source_url"] == site.url + "/?p=5"
    assert len(gemini.calls) == 2
    assert len(scrape(site, columns="item, price", max_pages=3).pages) == 3


def test_follows_relevant_links(site, gemini):
    site.add("/", '<a href="/blog">Blog</a><a href="/contact">Contact</a><a href="/broken">Team</a>')
    site.add("/contact", 'Asha <a href="mailto:asha@a.com">mail</a>')
    gemini.plan = lambda p: {"record": "person", "fields": fields("name", "email"),
                             "follow": [*link_numbers(p, "Team", "Contact"), 999]}
    gemini.extract = lambda p: {"rows": [{"name": "Asha", "email": "asha@a.com", "page_no": 2}]}
    result = scrape(site, "names and emails", max_pages=5)
    assert result.rows == [{"name": "Asha", "email": "asha@a.com", "source_url": site.url + "/contact"}]
    assert "/blog" not in site.hits
    assert any("404" in w for w in result.warnings)


def test_pagination_continues_on_followed_pages(site, gemini):
    site.add("/", '<a href="/list">Products</a>')
    site.add("/list", items(1, 5) + '<a rel="next" href="/list?p=2">2</a>')
    site.add("/list?p=2", items(6, 5))
    gemini.plan = lambda p: {"record": "item", "fields": fields("item", "price"), "follow": [1]}
    gemini.extract = item_rows
    assert len(scrape(site, max_pages=5).rows) == 10


def test_invented_contacts_are_removed(site, gemini):
    site.add("/", "<p>Asha, asha@a.com</p>")
    gemini.extract = lambda p: {"rows": [
        {"name": "Asha", "email": "asha@a.com", "phone": "+91 90000 00000", "page_no": 1},
        {"name": None, "email": "john@example.com", "phone": "N/A", "page_no": 1},
    ]}
    result = scrape(site, columns="name, email, phone")
    assert [(r["name"], r["email"], r["phone"]) for r in result.rows] == [("Asha", "asha@a.com", None)]
    assert any("Removed 2" in w for w in result.warnings)


def test_long_answers_are_split(site, gemini):
    site.add("/", f"<ul>{items(1, 900)}</ul>")
    gemini.extract = lambda p: "TRUNCATED" if len(item_rows(p)["rows"]) > 200 else item_rows(p)
    assert len(scrape(site, columns="item, price").rows) == 900


def test_partial_results_survive_quota(site, gemini):
    site.add("/", f"<ul>{items(1, 6000)}</ul>")
    seen = []

    def extract(prompt):
        seen.append(1)
        if len(seen) == 1:
            gemini.fail("*", 429, "quota", details=[{"quotaId": "GenerateRequestsPerDay"}])
        return item_rows(prompt)

    gemini.extract = extract
    result = scrape(site, columns="item, price")
    assert 0 < len(result.rows) < 6000 and any("incomplete" in w for w in result.warnings)


@pytest.mark.parametrize("status, text", [(404, "does not exist"), (403, "refuses"), (500, "server failed")])
def test_error_pages_never_reach_the_model(site, gemini, status, text):
    site.add("/", "<h1>Item 1 costs Rs 1</h1>", status=status)
    with pytest.raises(FetchError, match=text):
        scrape(site)
    assert gemini.calls == []


def test_robots(site, gemini):
    site.add("/robots.txt", "User-agent: *\nDisallow: /private", kind="text/plain")
    site.add("/private", items(1, 1))
    gemini.extract = item_rows
    with pytest.raises(FetchError, match="robots"):
        scrape(site, path="/private")
    assert len(scrape(site, path="/private", columns="item, price", respect_robots=False).rows) == 1


def test_non_html_sources(site, gemini):
    site.add("/data.txt", "Item 1 costs Rs 1\nItem 2 costs Rs 2", kind="text/plain")
    site.add("/file", b"\x00\x01", kind="application/octet-stream")
    gemini.extract = item_rows
    assert len(scrape(site, path="/data.txt", columns="item, price").rows) == 2
    with pytest.raises(FetchError, match="not a web page"):
        scrape(site, path="/file")


def test_missing_browser_falls_back(site, gemini, monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    site.add("/", items(1, 2))
    gemini.extract = item_rows
    result = scrape(site, columns="item, price")
    assert len(result.rows) == 2 and "playwright install chromium" in result.warnings[0]


def test_model_fallback_and_retry(site, gemini):
    site.add("/", items(1, 1))
    gemini.extract = item_rows
    gemini.fail("gemini-1.5-flash", 404)
    gemini.fail(MODELS[0], 503, times=2)
    result = run_scrape(Settings("k", "gemini-1.5-flash"), site.url, "items", "item, price")
    assert result.model == MODELS[0] and len(result.rows) == 1
    assert any("gemini-1.5-flash is not available" in w for w in result.warnings)


def test_api_errors_are_clear(site, gemini):
    site.add("/", items(1, 1))
    gemini.fail("*", 429, "quota", details=[{"quotaId": "GenerateRequestsPerDay"}])
    with pytest.raises(QuotaError, match="used up"):
        scrape(site)
    assert len(gemini.calls) == len(MODELS)
    gemini.failures.clear()
    gemini.fail("*", 400, "API key not valid. Please pass a valid API key.")
    with pytest.raises(AuthError, match="not valid"):
        scrape(site)
    with pytest.raises(AuthError):
        run_scrape(Settings("", MODELS[0]), site.url, "items")
    gemini.failures.clear()
    gemini.plan = lambda p: "not json"
    with pytest.raises(LLMError, match="unreadable"):
        scrape(site)


def test_saved_settings_apply_at_once(gemini):
    assert load_settings() == Settings("key-one", MODELS[0])
    save_settings("key-two", "google_genai/gemini-3.6-flash")
    assert load_settings() == Settings("key-two", "gemini-3.6-flash")
    save_settings("", "gemini-3.8-flash")
    assert load_settings() == Settings("key-two", "gemini-3.8-flash")
