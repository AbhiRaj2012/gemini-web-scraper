import streamlit as st

from scraper.settings import MODELS, Settings, load_settings, save_settings


def render_sidebar() -> Settings:
    settings = load_settings()
    with st.sidebar:
        st.header("🔑 API Settings")
        with st.form("settings", border=False):
            key = st.text_input(
                "Google API Key",
                type="password",
                placeholder="Saved. Type a new key to replace it" if settings.api_key else "Paste your key",
            )
            options = list(dict.fromkeys([settings.model, *MODELS]))
            model = st.selectbox("Model", options, accept_new_options=True)
            saved = st.form_submit_button("Save Settings")
        if saved:
            save_settings(key, model or "")
            st.session_state["settings_saved"] = True
            st.rerun()
        if st.session_state.pop("settings_saved", False):
            st.success("Saved!")
        st.caption("[Get a free API key](https://aistudio.google.com/apikey)")
    return settings
