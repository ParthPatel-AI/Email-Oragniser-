"""Custom labels: find what repeats and label it, or type your own label names and words."""
import anthropic
import pandas as pd
import streamlit as st

from mail_organiser import (MATCH_FIELDS, apply_custom, claude_labels, clean_label, load_custom_rules,
                            rule_query, save_custom_rules, scan_repeats, suggest_label)

gmail = st.session_state.gmail
SCOPES = {"Inbox": "in:inbox", "Unread in inbox": "in:inbox is:unread", "All mail": "-in:sent -in:spam -in:trash"}


def drain(gen, on_event):
    """Run a progress generator from mail_organiser, sending each event to on_event; return its result."""
    while True:
        try:
            on_event(next(gen))
        except StopIteration as stop:
            return stop.value


def run_rules(rules, scope, apply, first_match, archive):
    """Search each (label, query) over the whole scope, label the matches, and show live progress."""
    bar = st.progress(0.0, text="Searching…")
    log = st.container(height=220)
    end = None
    try:
        for ev in apply_custom(gmail, rules, scope, apply, first_match, archive):
            if ev["event"] == "custom":
                bar.progress(ev["step"] / ev["steps"], text=f"Rule {ev['step']}/{ev['steps']}")
                log.write(f"**{ev['label']}**: {ev['count']:,} emails")
            else:
                end = ev
    except Exception as e:  # labels added before the error stay
        st.error(f"Stopped ({type(e).__name__}): {e}", title="Something went wrong")
        return
    bar.progress(1.0, text="Done")
    verb = "Labelled" if end["applied"] else "Would label (preview)"
    st.success(f"{verb} **{end['labelled']:,}** emails.", title="Finished", icon=":material/task_alt:")
    st.dataframe(end["results"], hide_index=True, alt="Emails matched by each label rule.")


def run_options(prefix):
    """The shared run options; returns (first_match, archive)."""
    with st.container(horizontal=True):
        first = st.toggle("One label per email", value=True, key=f"{prefix}_first",
                          help="On: an email matched by an earlier row doesn't also get a later row's label.")
        archive = st.toggle("Move out of the inbox", value=False, key=f"{prefix}_archive",
                            help="Also archives the labelled emails, so they show only under their label. "
                                 "Undo by moving them back to the inbox in Gmail.")
    return first, archive


st.caption("Labels are only added (and, if you choose, emails are moved out of the inbox). Nothing is deleted.")
with st.container(horizontal=True, vertical_alignment="bottom"):
    mode = st.segmented_control("Workflow", ["Find repeated emails", "Create my own labels"], required=True,
                                default="Find repeated emails", key="custom_mode")
    scope = SCOPES[st.segmented_control("Emails", list(SCOPES), default="Inbox", required=True, key="custom_scope",
                                        help="All mail leaves out sent, spam and trash.")]

# ---------------------------------------------------------------- Find repeated emails
if mode == "Find repeated emails":
    st.markdown("**1. Scan** recent emails to see which senders and subject phrases repeat. "
                "**2. Tick** the ones you want and name their label. **3. Label** every matching email.")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        limit = st.slider("Recent emails to scan", 500, 10000, 3000, 500, key="scan_limit",
                          help="Reads about 20 emails a second.")
        min_count = st.number_input("Repeated at least", 2, 500, 3, key="scan_min")
        scan = st.button("Scan", type="primary", icon=":material/search:")

    if scan:
        bar = st.progress(0.0, text="Listing emails…")

        def on_scan(ev):
            if ev["event"] == "fetch":
                bar.progress(ev["done"] / ev["of"] if ev["of"] else 1.0,
                             text=f"Reading senders and subjects {ev['done']:,}/{ev['of']:,}…")
            elif ev["event"] == "claude":
                bar.progress(ev["done"] / ev["of"], text=f"Claude is suggesting labels {ev['done']:,}/{ev['of']:,}…")

        try:
            senders, phrases = drain(scan_repeats(gmail, scope, limit, int(min_count)), on_scan)
            suggestions = {s["key"]: suggest_label(s["key"], s["name"]) for s in senders}
            unknown = {s["key"]: (s["name"], s["subjects"]) for s in senders if not suggestions[s["key"]]}
            if st.session_state.claude is not None and unknown:
                suggestions.update(drain(claude_labels(st.session_state.claude, unknown), on_scan))
            st.session_state.scan_result = {
                "senders": pd.DataFrame({
                    "Use": False,
                    "Sender": [s["key"] for s in senders],
                    "Name": [s["name"] for s in senders],
                    "Emails": [s["count"] for s in senders],
                    "Example subject": [s["subjects"][0] if s["subjects"] else "" for s in senders],
                    "Label": [suggestions[s["key"]] for s in senders],
                }),
                "phrases": pd.DataFrame({"Use": False, "Phrase": [p for p, _ in phrases],
                                         "Emails": [c for _, c in phrases], "Label": ""}),
            }
            st.session_state.scan_id = st.session_state.get("scan_id", 0) + 1
            bar.progress(1.0, text="Scan finished")
        except anthropic.APIError as e:
            st.error(f"Claude stopped with an error ({type(e).__name__}). Try again without Claude.")
        except Exception as e:
            st.error(f"Scan stopped ({type(e).__name__}): {e}", title="Something went wrong")

    result = st.session_state.get("scan_result")
    if result:
        sid = st.session_state.scan_id
        label_col = st.column_config.TextColumn("Label", help="Type any label name. Suggestions come from the "
                                                "built-in rules (and Claude, if connected).", max_chars=225)
        tab_senders, tab_phrases = st.tabs([f"Senders ({len(result['senders'])})",
                                            f"Subject phrases ({len(result['phrases'])})"])
        with tab_senders:
            senders_df = st.data_editor(
                result["senders"], key=f"senders_{sid}", hide_index=True,
                disabled=["Sender", "Name", "Emails", "Example subject"],
                column_config={"Use": st.column_config.CheckboxColumn("Use", default=False), "Label": label_col},
                alt="Senders that repeat in the scanned emails, with how many emails each sent and a label to give "
                    "them.",
            )
        with tab_phrases:
            phrases_df = st.data_editor(
                result["phrases"], key=f"phrases_{sid}", hide_index=True, disabled=["Phrase", "Emails"],
                column_config={"Use": st.column_config.CheckboxColumn("Use", default=False), "Label": label_col},
                alt="Subject phrases that repeat in the scanned emails, with how many emails use each and a label "
                    "to give them.",
            )

        chosen = [{"label": clean_label(r.Label), "match": "Sender", "text": r.Sender}
                  for r in senders_df.itertuples() if r.Use]
        chosen += [{"label": clean_label(r.Label), "match": "Subject", "text": r.Phrase}
                   for r in phrases_df.itertuples() if r.Use]
        missing = [r["text"] for r in chosen if not r["label"]]
        rules = [(r["label"], rule_query(r["match"], r["text"])) for r in chosen if r["label"]]

        st.write(f"**{len(rules)}** ticked rows with a label. They're searched across all of "
                 f"*{st.session_state.custom_scope}*, not just the scanned emails.")
        if missing:
            st.warning(f"Give these ticked rows a label first: {', '.join(missing[:5])}"
                       + ("…" if len(missing) > 5 else ""))
        first, archive = run_options("scan")
        with st.container(horizontal=True):
            preview = st.button("Preview counts", icon=":material/visibility:", disabled=not rules, key="scan_preview")
            go = st.button("Label emails", type="primary", icon=":material/label:", disabled=not rules or bool(missing),
                           key="scan_apply")
        if preview or go:
            if go:
                save_custom_rules(r for r in chosen if r["label"])
            run_rules(rules, scope, apply=go, first_match=first, archive=archive)

# ---------------------------------------------------------------- Create my own labels
else:
    st.markdown("Add one row per rule: the **label** to give, **where** to look, and the **words or phrases** to "
                "match. Separate alternatives with commas; a phrase with spaces is matched exactly. "
                "Rules you used before are loaded here.")
    if "manual_rules" not in st.session_state:
        saved = load_custom_rules()
        st.session_state.manual_rules = pd.DataFrame({
            "Label": pd.Series([r["label"] for r in saved], dtype="string"),
            "Match in": pd.Series([r["match"] for r in saved], dtype="string"),
            "Words or phrases": pd.Series([r["text"] for r in saved], dtype="string"),
        })
    edited = st.data_editor(
        st.session_state.manual_rules, key="manual_editor", num_rows="dynamic", hide_index=True,
        column_config={
            "Label": st.column_config.TextColumn("Label", required=True, max_chars=225,
                                                 help="New or existing label name. Use / for a nested label."),
            "Match in": st.column_config.SelectboxColumn("Match in", options=list(MATCH_FIELDS), default="Subject",
                                                         required=True, help="Sender: name or address. "
                                                         "Subject: the subject line. Anywhere: subject and body."),
            "Words or phrases": st.column_config.TextColumn(
                "Words or phrases", required=True, max_chars=500,
                help='For example: invoice, receipt, "payment received"   or   hdfcbank.net, alerts@kotak.com'),
        },
        alt="Your label rules: label name, where to look, and the words or phrases to match.",
    )
    rows = [{"label": clean_label(r[0]), "match": r[1], "text": str(r[2] or "").strip()}
            for r in edited.itertuples(index=False, name=None) if pd.notna(r[0]) and pd.notna(r[2])]
    rows = [r for r in rows if r["label"] and r["text"] and rule_query(r["match"], r["text"])]
    rules = [(r["label"], rule_query(r["match"], r["text"])) for r in rows]

    if "user_labels" not in st.session_state:
        try:
            labels = gmail.users().labels().list(userId="me").execute()["labels"]
            st.session_state.user_labels = sorted(l["name"] for l in labels if l.get("type") == "user")
        except Exception:
            st.session_state.user_labels = []
    if st.session_state.user_labels:
        with st.expander(f"Your existing Gmail labels ({len(st.session_state.user_labels)})"):
            st.write(", ".join(st.session_state.user_labels))

    st.write(f"**{len(rules)}** complete rules.")
    first, archive = run_options("manual")
    with st.container(horizontal=True):
        preview = st.button("Preview counts", icon=":material/visibility:", disabled=not rules, key="manual_preview")
        go = st.button("Label emails", type="primary", icon=":material/label:", disabled=not rules,
                       key="manual_apply")
    if preview or go:
        if go:
            save_custom_rules(rows)
        run_rules(rules, scope, apply=go, first_match=first, archive=archive)
