#!/usr/bin/env python3
"""Bulk-label Gmail without AI. Only adds labels: never deletes, archives or marks as read.

  pip install google-api-python-client google-auth-oauthlib
  python organise_gmail.py           # preview, changes nothing
  python organise_gmail.py --apply   # add the labels

How to teach it (no code editing):
  * Fill the "category" column in review.csv, then run again.
  * Or label a few emails by hand in Gmail; it learns those senders.
Rules are saved in rules.json, which you can also edit.
"""
import csv
import json
import sys
from collections import Counter
from email.utils import parseaddr
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

# Checked in order; an email gets the first category that matches.
DEFAULT_RULES = [
    ("Documents", [
        "from:(alerts@hdfcbank.net OR nse.co.in OR bseindia.in OR cdslindia.co.in OR ckycindia.in OR dhan.co)",
        "from:no-reply@fundingpips.com subject:order",
        "subject:(statement OR invoice OR receipt) has:attachment -category:promotions",
    ]),
    ("Professional", [
        "from:(match.indeed.com OR infosys.com OR njgroup.in OR careers.ascendion.com OR mercedes-benz.com)",
        "to:mercedes-benz.com",
    ]),
    ("Advertisement", [
        "category:promotions",
        "from:(we@fundingpips.com OR news@nvidia.com OR jobslooker.com OR unstop.news OR intch.org)",
    ]),
]


def login():
    token = Path("token.json")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
        creds = flow.run_local_server(port=0)
    token.touch(mode=0o600)  # holds a Gmail refresh token: readable by this user only
    token.chmod(0o600)
    token.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds)


def search(gmail, query):
    ids, page = [], None
    while True:
        res = gmail.users().messages().list(
            userId="me", q=query, maxResults=500, pageToken=page
        ).execute(num_retries=5)
        ids += [m["id"] for m in res.get("messages", [])]
        page = res.get("nextPageToken")
        if not page:
            return ids


def label_id(gmail, name):
    labels = gmail.users().labels().list(userId="me").execute()["labels"]
    for label in labels:
        if label["name"] == name:
            return label["id"]
    return gmail.users().labels().create(userId="me", body={"name": name}).execute()["id"]


RULES_FILE, REVIEW_FILE = Path("rules.json"), Path("review.csv")
SAMPLE = 2000  # unmatched emails to group by sender for review.csv


def load_config():
    if RULES_FILE.exists():
        return json.loads(RULES_FILE.read_text(encoding="utf-8"))
    return {"queries": dict(DEFAULT_RULES), "senders": {}}


def read_review(config):
    """Copy the categories you typed in review.csv into the config."""
    if not REVIEW_FILE.exists():
        return
    names = {n.lower(): n for n in config["queries"]}
    with REVIEW_FILE.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            choice = (row.get("category") or "").strip()
            if choice:
                name = names.setdefault(choice.lower(), choice)
                config["queries"].setdefault(name, [])
                config["senders"][row["sender"].lower()] = name


def sender_of(gmail, message_id):
    msg = gmail.users().messages().get(
        userId="me", id=message_id, format="metadata", metadataHeaders=["From"]
    ).execute(num_retries=5)
    headers = msg["payload"].get("headers", [])
    return parseaddr(headers[0]["value"])[1].lower() if headers else ""


def learn(gmail, names):
    """Senders whose labelled emails (2 or more) all share one category."""
    seen = {}
    for name in names:
        for i in search(gmail, f'label:"{name}" -from:me')[:300]:
            seen.setdefault(sender_of(gmail, i), []).append(name)
    return {s: n[0] for s, n in seen.items() if s and len(n) > 1 and len(set(n)) == 1}


def main():
    apply = "--apply" in sys.argv
    gmail = login()
    config = load_config()
    read_review(config)
    names = list(config["queries"])

    # Your choices win, then learned senders, then the general rules.
    senders = {**learn(gmail, names), **config["senders"]}
    plan = [(name, f"from:{sender}") for sender, name in senders.items()]
    plan += [(name, q) for name, queries in config["queries"].items() for q in queries]

    groups, done = {name: [] for name in names}, set()
    for name, query in plan:
        new = [i for i in search(gmail, f"({query}) -from:me") if i not in done]
        done.update(new)
        groups[name] += new

    for name, ids in groups.items():
        print(f"{name}: {len(ids)} emails")
        if apply and ids:
            target = label_id(gmail, name)
            for start in range(0, len(ids), 1000):
                gmail.users().messages().batchModify(
                    userId="me",
                    body={"ids": ids[start:start + 1000], "addLabelIds": [target]},
                ).execute(num_retries=5)

    rest = [i for i in search(gmail, "in:inbox -from:me") if i not in done]
    print(f"Unmatched: {len(rest)}. Grouping up to {SAMPLE} by sender...")
    counts = Counter(sender_of(gmail, i) for i in rest[:SAMPLE])
    RULES_FILE.write_text(json.dumps(config, indent=2), encoding="utf-8")
    with REVIEW_FILE.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["sender", "emails_in_sample", "category"])
        writer.writerows([s, n, ""] for s, n in counts.most_common() if s)
    print(f"Open {REVIEW_FILE}, fill in 'category', and run again.")
    if not apply:
        print("Preview only. Run with --apply to add the labels.")


if __name__ == "__main__":
    main()
