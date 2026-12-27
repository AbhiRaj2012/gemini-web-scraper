import logging

import streamlit as st

from scraper import run_scrape
from scraper.errors import ScraperError
from ui.results import render_results
from ui.sidebar import render_sidebar

st.set_page_config(page_title="API Scraping Agent", layout="wide", page_icon="🤖")
settings = render_sidebar()

st.title("API-Powered Scraping Agent 🤖")
with st.form("scrape"):
    url = st.text_input("URL", "https://infostatics.in/")
    intent = st.text_input("What to extract?", "Extract names and emails")
    with st.expander("Options"):
        columns = st.text_input("Columns", placeholder="name, email, phone (leave empty to let Gemini choose)")
        max_pages = st.slider("Maximum pages to read", 1, 25, 5)
        respect_robots = st.checkbox("Respect robots.txt", True)
    submitted = st.form_submit_button("Run Extraction", type="primary")

if submitted:
    st.session_state.pop("result", None)
    if not settings.api_key:
        st.error("Please enter your Google API Key in the sidebar.")
    else:
        with st.status("Agent active...", expanded=True) as status:
            try:
                st.session_state["result"] = run_scrape(
                    settings, url, intent, columns, max_pages, respect_robots, notify=st.write
                )
                status.update(label="Done", state="complete", expanded=False)
            except ScraperError as e:
                status.update(label="Extraction failed", state="error")
                st.error(str(e))
            except Exception as e:
                logging.exception("Extraction failed")
                status.update(label="Extraction failed", state="error")
                st.error(f"Unexpected error: {type(e).__name__}: {e}")

if "result" in st.session_state:
    render_results(st.session_state["result"])
