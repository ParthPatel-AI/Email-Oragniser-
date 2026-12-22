"""Gmail organiser web app: streamlit run app.py

This file holds what both pages share (Claude in the sidebar, Gmail sign-in); the pages are in app_pages/.
"""
import json

import anthropic
import streamlit as st

from mail_organiser import CLAUDE_MODEL, login

st.set_page_config(page_title="Gmail organiser", page_icon=":material/mail:", layout="wide")
st.session_state.setdefault("claude", None)

guide = st.Page("app_pages/guide.py", title="Guide", icon=":material/menu_book:",
                help="Step-by-step setup and how to use each page. Works before you sign in.")
page = st.navigation(
    [
        guide,
        st.Page("app_pages/auto_organise.py", title="Auto organise", icon=":material/auto_awesome:", default=True,
                help="Sorts the whole mailbox into ready-made categories using built-in rules, domain patterns "
                     "and, if connected, Claude."),
        st.Page("app_pages/custom_labels.py", title="Custom labels", icon=":material/label:",
                help="Your own labels: find the senders and phrases that repeat most and label them, or type "
                     "your own label names and words."),
    ],
    position="top",
)

# ---------- Claude (optional), in the sidebar ----------
with st.sidebar:
    st.header(":material/smart_toy: Claude (optional)")
    st.caption(f"Without Claude, the built-in rules and domain patterns do the sorting. With Claude ({CLAUDE_MODEL}), "
               "senders the rules can't place are sent to Claude, as their address, display name and up to three "
               "subject lines (never the email body), and Claude picks their label.")
    if st.session_state.claude is None:
        how = st.segmented_control("Connect with", ["Claude sign-in", "API key"], default="Claude sign-in",
                                   key="claude_how")
        key = ""
        if how == "Claude sign-in":
            st.markdown("In a terminal, run `ant auth login` and approve in the browser "
                        "([install `ant`](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)). "
                        "Usage is billed to the Claude Console organization you pick.")
        elif how == "API key":
            key = st.text_input("Anthropic API key", type="password", key="claude_key",
                                help="Create one at platform.claude.com/keys/api-keys. Kept only for this session.")
        if st.button("Connect Claude", icon=":material/link:", disabled=how is None or (how == "API key" and not key)):
            try:
                client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
                client.models.retrieve(CLAUDE_MODEL)  # free check that the credential works
                st.session_state.claude = client
                st.session_state.pop("claude_key", None)  # don't keep the typed key around in the widget
                st.rerun()
            except anthropic.AuthenticationError:
                st.error("Claude rejected these credentials. Sign in again with `ant auth login`, or check the key.")
            except anthropic.APIConnectionError:
                st.error("Couldn't reach the Claude API. Check your internet connection.")
            except Exception as e:  # e.g. no credentials found at all
                if "Could not resolve authentication" in str(e):
                    st.error("No Claude sign-in found on this computer. Run `ant auth login` in a terminal, "
                             "or choose API key.")
                else:
                    st.error(f"Couldn't connect to Claude: {type(e).__name__}")
    else:
        st.success("Claude is connected.", icon=":material/check_circle:")
        if st.button("Disconnect Claude", icon=":material/link_off:"):
            st.session_state.claude = None
            st.rerun()

st.title("Gmail organiser", icon=":material/mail:")
if page.title == guide.title:  # the guide works without signing in
    page.run()
    st.stop()

# ---------- Gmail sign-in (shared by the organising pages) ----------
if "gmail" not in st.session_state:
    st.page_link(guide, label="New here? Read the step-by-step guide", icon=":material/menu_book:")
    st.markdown(
        "**Before you start** (one time, in [Google Cloud Console](https://console.cloud.google.com/)):\n"
        "1. Enable the **Gmail API**.\n"
        "2. **OAuth consent screen → Audience → Test users**: add the Gmail address you want to organise.\n"
        "3. **Credentials → Create credentials → OAuth client ID → Desktop app**, then download the JSON."
    )
    uploaded = st.file_uploader("Upload your credentials JSON", type="json", max_upload_size=1)
    if uploaded:
        try:
            config = json.load(uploaded)
            if not isinstance(config, dict):
                raise ValueError("this file isn't a Google OAuth client JSON")
            with st.spinner("A Google sign-in tab has opened in your browser. Approve access there…"):
                st.session_state.gmail = login(config)
            st.rerun()
        except ValueError as e:  # bad JSON or wrong client type: safe to show
            st.error(f"Sign-in failed: {e}")
        except Exception as e:
            st.error(f"Sign-in failed ({type(e).__name__}). Check the file and that your address is a test user.")
    st.stop()

gmail = st.session_state.gmail
if "profile" not in st.session_state:
    st.session_state.profile = gmail.users().getProfile(userId="me").execute()
profile = st.session_state.profile

with st.container(horizontal=True, vertical_alignment="center"):
    st.success(f"Signed in as **{profile['emailAddress']}** · {profile['messagesTotal']:,} emails in the account",
               icon=":material/account_circle:")
    if st.button("Sign out", icon=":material/logout:"):
        st.session_state.clear()
        st.rerun()

page.run()
