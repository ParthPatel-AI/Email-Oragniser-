"""Automatic organising: the built-in rules, domain patterns and (optionally) Claude."""
import anthropic
import streamlit as st

from mail_organiser import CATEGORIES, GMAIL_TABS, TONES, organise

gmail = st.session_state.gmail

# ---------- Options ----------
SCOPES = {
    "Inbox": "in:inbox",
    "Unread in inbox": "in:inbox is:unread",
    "All mail": "-in:sent -in:spam -in:trash",
}
with st.container(horizontal=True, vertical_alignment="bottom"):
    scope = SCOPES[st.segmented_control("Emails to organise", list(SCOPES), default="Inbox", required=True,
                                        key="scope", help="All mail leaves out sent, spam and trash.")]
    deep = st.slider("Leftover emails to check sender by sender", 0, 5000, 3000, 250, key="deep",
                     help="After the fast search rules, reads the sender of this many unmatched emails to place them "
                          "by domain patterns (and Claude, if connected). About 20 emails a second.")
    apply = st.toggle("Apply labels in Gmail", value=True, key="apply",
                      help="Off = preview the counts without changing anything.")

with st.expander("Categories and rules"):
    st.caption("An email gets the first label that matches: known providers, then words in the sender's name or "
               "address, then subject words, then Gmail's tabs, then domain patterns and Claude for what's left. "
               "Tone labels are added on top. Edit CATEGORIES in mail_organiser.py to change them.")
    st.dataframe(
        [{"Label": n, "Providers": len(r["from"]), "Sender words": ", ".join(r["words"]),
          "Subject words": ", ".join(r["subject"])} for n, r in CATEGORIES.items()]
        + [{"Label": n, "Providers": 0, "Sender words": "", "Subject words": q} for n, q in GMAIL_TABS]
        + [{"Label": f"{n} (tone)", "Providers": 0, "Sender words": "", "Subject words": q} for n, q in TONES],
        hide_index=True, alt="The rules behind each label: known providers, sender words and subject words.",
    )

claude = st.session_state.claude
label = "Start organising" + (" with Claude" if claude else "")
if not st.button(label, type="primary", icon=":material/play_arrow:"):
    st.stop()

# ---------- Run, with live progress ----------
bar = st.progress(0.0, text="Counting emails…")
left, right = st.columns([3, 2])
left.subheader("Live log")
log = left.container(height=420)
right.subheader("Labels so far")
table = right.empty()


def show_counts(counts):
    table.dataframe([{"Label": k, "Emails": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1]) if v],
                    hide_index=True, alt="Number of emails given each label so far.")


try:
    for ev in organise(gmail, apply=apply, scope=scope, deep=deep, claude=claude):
        kind = ev["event"]
        if kind == "start":
            log.write(f"Found **{ev['total']:,}** emails to organise.")
        elif kind == "rule":
            share = ev["done"] / ev["total"] if ev["total"] else 1.0
            bar.progress(share, text=f"Rule {ev['step']}/{ev['steps']} · {ev['done']:,}/{ev['total']:,} labelled")
            if ev["new"]:
                log.write(f"**{ev['label']}** +{ev['new']:,} · `{ev['query'][:90]}`")
            show_counts(ev["counts"])
        elif kind == "tone":
            log.write(f"Tone **{ev['label']}**: {ev['count']:,} emails")
        elif kind == "fetch":
            bar.progress(ev["done"] / ev["of"] if ev["of"] else 1.0,
                         text=f"Reading leftover senders {ev['done']:,}/{ev['of']:,}…")
        elif kind == "patterns":
            log.write(f"Domain patterns placed **{ev['matched']:,}** of {ev['senders']:,} leftover senders.")
        elif kind == "claude":
            bar.progress(ev["done"] / ev["of"], text=f"Claude is labelling senders {ev['done']:,}/{ev['of']:,}…")
            if ev["note"]:
                log.warning(ev["note"])
        elif kind == "leftovers":
            log.write(f"Leftover step labelled **{ev['labelled']:,}** more emails.")
            show_counts(ev["counts"])
        elif kind == "end":
            bar.progress(1.0, text="Done")
            verb = "Labelled" if ev["applied"] else "Would label (preview)"
            st.success(f"{verb} **{ev['labelled']:,}** of {ev['total']:,} emails. "
                       f"{ev['unmatched']:,} didn't match anything.", title="Finished", icon=":material/task_alt:")
            st.write("Tone labels: " + " · ".join(f"**{k}** {v:,}" for k, v in ev["tones"].items()))
            if ev["leftover"]:
                st.subheader("Senders still unlabelled")
                st.caption("Add these to CATEGORIES in mail_organiser.py" +
                           ("" if ev["used_claude"] else ", or connect Claude in the sidebar") + ", and run again.")
                st.dataframe([{"Sender": k, "Emails": n} for k, n in ev["leftover"]], hide_index=True,
                             alt="Senders that no rule, pattern or Claude placed, with how many emails each sent.")
except anthropic.APIError as e:  # labels applied so far stay applied
    st.error(f"Claude stopped with an error: {e}. Labels added before this point stay.", title="Claude error")
except Exception as e:
    st.error(f"Stopped: {e}. Labels added before this point stay.", title="Something went wrong")
