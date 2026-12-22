"""Step-by-step guide: shows README.md, so the app and the repository give the same instructions."""
from pathlib import Path

import streamlit as st

readme = Path(__file__).resolve().parent.parent / "README.md"
st.markdown(readme.read_text(encoding="utf-8").split("\n", 1)[1])  # skip the README's own title
