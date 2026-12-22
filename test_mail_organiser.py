"""Offline checks of the rules, pattern guessing and Claude step: python test_mail_organiser.py"""
import json
from types import SimpleNamespace

import mail_organiser as mo

plan = mo.build_plan()
assert all(len(q) < 1500 for _, q in plan), "a Gmail query is too long"
first_subject = next(i for i, (_, q) in enumerate(plan) if q.startswith("subject:"))
assert all(q.startswith("from:") for _, q in plan[:first_subject]), "sender rules must come before subject words"

# Domain patterns for senders no rule knows.
assert mo.guess_label("naukrialerts.in", "") == "Job Alerts"            # brand stem
assert mo.guess_label("mybank.bank.in", "") == "Finance"                # domain ending
assert mo.guess_label("tax.state.gov", "") == "Government"
assert mo.guess_label("cs.stanford.edu", "") == "Learning"
assert mo.guess_label("acme.io", "Acme Careers") == "Job Applications"  # word in the sender name
assert mo.guess_label("friend@gmail.com", "A Friend") == "Personal"
assert mo.guess_label("zzqx.io", "") is None
assert "amazon" not in mo.BRAND_STEMS, "stems shared by two categories must not be used"
assert mo.sender_key("HDFC Bank <alerts@HDFCBank.net>") == ("hdfcbank.net", "HDFC Bank")
assert mo.sender_key("Jo <jo@gmail.com>") == ("jo@gmail.com", "Jo")


# Fake Gmail: "a" matches a provider rule and a subject rule, "b" only a subject rule, "c" nothing.
def fake_search(gmail, query):
    if query == "in:inbox -from:me":
        return ["a", "b", "c", "d"]
    if "glassdoor.com" in query:
        return ["a"]
    if "subject:" in query and '"your order"' in query:
        return ["a", "b"]
    return []


def fake_headers(gmail, ids, **kw):
    yield {"event": "fetch", "done": len(ids), "of": len(ids)}
    return {"c": ("Zzqx <hi@zzqx.io>", "Your weekly plan"), "d": ("Pal <pal@gmail.com>", "dinner?")}


class FakeClaude:
    def __init__(self):
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        assert kw["model"] == "claude-opus-5-5" and "zzqx.io" in kw["messages"][0]["content"]
        text = json.dumps({"results": [{"sender": "zzqx.io", "label": "Dev & Tech"}]})
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


mo.search, mo.fetch_headers = fake_search, fake_headers
end = list(mo.organise(gmail=None, apply=False, deep=0))[-1]
assert {k: v for k, v in end["counts"].items() if v} == {"Job Alerts": 1, "Shopping": 1}, end["counts"]
assert end["labelled"] == 2 and end["unmatched"] == 2, end

end = list(mo.organise(gmail=None, apply=False, claude=FakeClaude()))[-1]
assert end["counts"]["Dev & Tech"] == 1 and end["counts"]["Personal"] == 1, end["counts"]
assert end["unmatched"] == 0, end

# Custom rules: user text becomes a well-formed Gmail query; quotes/brackets can't break out of it.
assert mo.rule_query("Subject", 'invoice, "payment received"') == 'subject:("invoice" OR "payment received")'
assert mo.rule_query("Sender", "hdfcbank.net") == 'from:("hdfcbank.net")'
assert mo.rule_query("Anywhere", "order") == '("order")'
assert mo.rule_query("Anywhere", "in:trash") == '("in:trash")'  # quoted: matched as text, not as an operator
assert mo.rule_query("Subject", 'a") -label:x ("b') == 'subject:("a -label:x b")'
assert mo.rule_query("Subject", " , ") is None and mo.rule_query("Body", "x") is None
assert mo.clean_label("  Bills / ") == "Bills" and mo.clean_label("inbox") == "" and len(mo.clean_label("x" * 300)) == 225

phrases = dict(mo.repeated_phrases(["Your job alert: Python", "Job alert: Java roles", "New job alert today",
                                    "Invoice 123", "Invoice 456", "Invoice 789"], min_count=3))
assert phrases.get("job alert") == 3 and phrases.get("invoice") == 3 and "job" not in phrases, phrases

calls = []
mo.search = lambda gmail, q: calls.append(q) or (["a", "b"] if "first" in q else ["b", "c"])
end = list(mo.apply_custom(None, [("L1", "first"), ("L2", "second")], apply=False))[-1]
assert [r["Emails"] for r in end["results"]] == [2, 1] and end["labelled"] == 3, end
assert all(q.endswith("in:inbox -from:me") for q in calls), calls
print("ok")
