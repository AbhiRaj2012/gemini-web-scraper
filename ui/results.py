import pandas as pd
import streamlit as st

from scraper import ScrapeResult

from .export import to_csv, to_excel


def render_results(result: ScrapeResult) -> None:
    for warning in result.warnings:
        st.warning(warning)
    pages = len(result.pages)
    read = f"{pages} page{'s' if pages != 1 else ''} read with {result.model}"
    if not result.rows:
        st.info(f"No matching data found. {read}. Try rewording the request, or allow more pages.")
    else:
        df = pd.DataFrame(result.rows, columns=result.columns)
        st.subheader(f"{len(df)} row{'s' if len(df) != 1 else ''}")
        st.caption(read)
        st.dataframe(df, width="stretch", hide_index=True)
        left, right, _ = st.columns([1, 1, 4])
        left.download_button("Download CSV", to_csv(df), "extracted_data.csv", "text/csv")
        right.download_button(
            "Download Excel",
            to_excel(df),
            "extracted_data.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    with st.expander("Pages read"):
        for url in result.pages:
            st.text(url)
