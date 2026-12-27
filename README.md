# 🕵️‍♂️ Gemini Autonomous Web Scraper

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?logo=streamlit&logoColor=white)
![Gemini](https://img.shields.io/badge/Google%20Gemini-8E75B2?logo=google&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-2EBA5F?logo=playwright&logoColor=white)

Give it a URL and describe the data you want. Gemini chooses the columns, picks the pages worth opening on that site, and returns a table you can download as CSV or Excel.

## ✨ Features
* **Columns from your request:** "Extract job titles, salaries and cities" gives exactly those columns. You can also type the columns yourself.
* **Multi-page:** follows "next" links and relevant pages on the same site, up to the limit you set.
* **JavaScript sites:** pages load in headless Chromium and are scrolled to trigger lazy loading.
* **Checked contacts:** emails, phone numbers and links that do not appear on the page are removed.
* **Long lists:** large pages are split, and answers that are too long are retried in smaller parts.
* **Model fallback:** if a model is retired, overloaded or out of quota, the next one is used and the app tells you.

## 🚀 Quick Start

You need Python 3.10+ and a free [Google Gemini API key](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/AbhiRaj2012/gemini-web-scraper.git
cd gemini-web-scraper
python -m venv venv

# Windows:
venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate

pip install -r requirements.txt
playwright install chromium
streamlit run main.py
```

Paste the key in the sidebar and click **Save Settings**, or copy `.env.example` to `.env` and fill it in.

## 🛠️ Usage
1. Enter the URL and what to extract.
2. Under **Options**, set the maximum pages and, if you like, the exact columns.
3. Click **Run Extraction**, then download the CSV or Excel file.

A run normally makes one Gemini request to plan and one for about every 60,000 characters of page text.

## 📁 Structure
```
main.py              Streamlit page
ui/                  sidebar, results table, CSV/Excel export
scraper/
  settings.py        API key and model
  fetcher.py         Chromium loading, HTTP fallback, robots.txt
  cleaner.py         HTML to compact text and links
  planner.py         columns and pages to open
  extractor.py       batching, extraction, checks, duplicates
  llm.py             Gemini calls, retries, model fallback
  pipeline.py        the full run
tests/               pytest suite with a local site and a fake Gemini API
```

## 🧪 Tests
```bash
pip install -r requirements-dev.txt
pytest
```

## ⚠️ Limits and disclaimer
Pages behind a login, and sites that refuse automated visits, are reported rather than bypassed. PDF files are not read. Page text is sent to the Gemini API for processing.

This tool is for educational and authorized data extraction only. Always respect a website's robots.txt file and Terms of Service.
