import io

import pandas as pd
import pytest
from openpyxl import load_workbook

from scraper.cleaner import Page, parse_page
from scraper.errors import FetchError
from scraper.extractor import OVERLAP_CHARS, Verifier, dedupe, split_text
from scraper.planner import Field, parse_columns
from scraper.urls import normalize_url, page_key, same_site
from ui.export import to_csv, to_excel


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("infostatics.in", "https://infostatics.in/"),
        ("  http://a.com/x?y=1#top ", "http://a.com/x?y=1"),
        ("//a.com/b", "https://a.com/b"),
        ("localhost:8000/a", "http://localhost:8000/a"),
        ("HTTPS://a.com", "https://a.com/"),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "hello", "ftp://a.com", "not a url.com", "file:///etc/passwd", "http://a.com:abc/"])
def test_bad_urls(raw):
    with pytest.raises(FetchError):
        normalize_url(raw)


def test_page_identity():
    assert page_key("https://www.a.com/x/") == page_key("http://a.com/x")
    assert page_key("https://a.com/x?p=1") != page_key("https://a.com/x?p=2")
    assert same_site("https://www.a.com", "https://a.com/b") and not same_site("https://a.com", "https://b.com")


def cfemail(address, key=0x42):
    return bytes([key, *(ord(c) ^ key for c in address)]).hex()


def test_parse_page_keeps_contacts_and_structure():
    html = f"""<html><head><title>T</title><link rel="next" href="/p2">
      <script type="application/ld+json">{{"@type":"Person","email":"ld@a.com"}}</script></head>
      <body><script>var hidden = 1</script><h2>Team</h2>
      <div>Asha<br>Lead</div><a href="mailto:asha@a.com?subject=x">Write to us</a>
      <a href="tel:+91%2098765%2043210">Call</a>
      <a class="__cf_email__" href="/cdn-cgi/l/email-protection" data-cfemail="{cfemail('cf@a.com')}">[protected]</a>
      <p>ravi [at] a [dot] com</p>
      <table><tr><th>Name</th><th>Price</th></tr><tr><td>Pen</td><td>₹10</td></tr></table>
      <a href="about">About</a><a href="https://other.com/x">Other</a><a href="/f.pdf">File</a></body></html>"""
    page = parse_page(html, "https://a.com/dir/")
    for expected in ["## Team", "Asha\nLead", "asha@a.com", "+91 98765 43210", "cf@a.com", "ravi@a.com",
                     "Name | Price\nPen | ₹10", "https://a.com/dir/about", "https://other.com/x", "ld@a.com"]:
        assert expected in page.text
    assert "hidden" not in page.text
    assert page.links == [("About", "https://a.com/dir/about")]
    assert page.next_url == "https://a.com/p2"


@pytest.mark.parametrize("label, found", [("Next", True), ("next page »", True), ("›", True), ("Next steps", False)])
def test_next_link(label, found):
    page = parse_page(f'<body><a href="?page=2">{label}</a></body>', "https://a.com/list")
    assert page.next_url == ("https://a.com/list?page=2" if found else None)


def test_deeply_nested_html():
    html = "<div>" * 3000 + "deep" + "</div>" * 3000
    assert parse_page(html, "https://a.com/").text.count("<") == 0


def test_columns():
    fields = parse_columns("Name, E-mail, Phone No, Profile URL, name, source_url")
    assert [(f.name, f.kind) for f in fields] == [
        ("name", "text"), ("e_mail", "email"), ("phone_no", "phone"), ("profile_url", "url"),
        ("source_url_value", "text"),
    ]


def test_split_covers_all_lines():
    lines = [f"row {i} " + "x" * (i % 90) for i in range(3000)]
    parts = split_text("\n".join(lines), 5000)
    assert all(len(p) <= 5000 for p in parts)
    assert set(lines) <= {line for p in parts for line in p.split("\n")}
    assert "".join(split_text("y" * 20000, 5000)).count("y") >= 20000
    assert OVERLAP_CHARS < 5000


def test_verifier():
    v = Verifier(Page("https://a.com/", "", "Mail Asha@A.com, call +91 98765-43210 (080) 2345 6789 [https://a.com/p/1]"))
    email, phone, url = Field("e", "email"), Field("p", "phone"), Field("u", "url")
    assert v.accepts(email, "asha@a.com") and not v.accepts(email, "asha@gmail.com")
    assert v.accepts(phone, "+91 98765 43210") and v.accepts(phone, "080-23456789")
    assert not v.accepts(phone, "+91 11111 11111")
    assert v.accepts(url, "https://a.com/p/1") and not v.accepts(url, "https://a.com/p/2")


def test_dedupe_keeps_fuller_rows():
    rows = [
        {"name": "Asha", "email": None}, {"name": "ASHA", "email": "a@a.com"}, {"name": "Asha", "email": None},
        {"name": "Asha", "email": "b@a.com"}, {"name": None, "email": "c@a.com"},
    ]
    assert [r["email"] for r in dedupe(rows, ["name", "email"])] == ["a@a.com", "b@a.com", "c@a.com"]


def test_exports():
    df = pd.DataFrame([{"name": "अमित ₹", "phone": "+919876543210", "x": "=1+1"}])
    assert to_csv(df).startswith(b"\xef\xbb\xbf")
    sheet = load_workbook(io.BytesIO(to_excel(df))).active
    assert [c.value for c in sheet[2]] == ["अमित ₹", "+919876543210", "=1+1"]
    assert {c.data_type for c in sheet[2]} == {"s"}
