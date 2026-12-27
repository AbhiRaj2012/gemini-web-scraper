from pathlib import Path

from streamlit.testing.v1 import AppTest

MAIN = str(Path(__file__).resolve().parent.parent / "main.py")


def find(elements, label):
    return next(e for e in elements if e.label == label)


def run_app(at, url):
    find(at.text_input, "URL").set_value(url)
    find(at.text_input, "Columns").set_value("name, email")
    return find(at.button, "Run Extraction").click().run()


def test_full_flow(site, gemini):
    site.add("/", "Asha asha@a.com")
    gemini.extract = lambda p: {"rows": [{"name": "Asha", "email": "asha@a.com", "page_no": 1}]}
    at = AppTest.from_file(MAIN, default_timeout=60).run()
    assert not at.exception
    run_app(at, site.url)
    assert not at.exception and not at.error
    assert at.dataframe[0].value.iloc[0]["email"] == "asha@a.com"
    at.run()
    assert len(at.dataframe) == 1

    find(at.text_input, "Google API Key").set_value("key-two")
    find(at.button, "Save Settings").click().run()
    assert at.success[0].value == "Saved!"
    run_app(at, site.url)
    assert gemini.calls[-1]["key"] == "key-two"

    run_app(at, site.url + "/missing")
    assert "404" in at.error[0].value and len(at.dataframe) == 0
