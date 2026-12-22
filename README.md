# Gmail organiser

Sorts a Gmail inbox into labels, from a web page that runs on your own computer. Labels are only **added**: nothing is deleted, and emails stay in the inbox unless you choose "Move out of the inbox".

- **Auto organise** sorts everything into ready-made categories (Job Alerts, Finance, Shopping, Travel, Security & Accounts, Newsletters and more), using about 650 known senders, words in sender names, subject phrases, Gmail's own tabs and domain patterns. Tone labels (Action Required, Good News, Bad News) are added on top.
- **Custom labels** lets you choose:
  - **Find repeated emails:** scan recent mail, see which senders and subject phrases repeat most and how often, tick the ones you want, name their label, and label every matching email.
  - **Create my own labels:** type label names and the words, phrases or senders that should go to each.
- **Claude (optional)** labels the senders the rules can't place.

## 1. One-time setup in Google Cloud (about 5 minutes)

1. Open https://console.cloud.google.com/ and create a project (or pick one).
2. **APIs & Services → Library**: search for **Gmail API** and click **Enable**.
3. **OAuth consent screen** (or **Google Auth Platform**): choose **External**, fill in an app name and your email.
4. **Audience → Test users → Add users**: add every Gmail address you want to organise, then **Save**. Without this, Google shows "Access blocked … has not completed the Google verification process".
5. **Credentials → Create credentials → OAuth client ID**: Application type **Desktop app** (not "Web application", which fails with `redirect_uri_mismatch`). Click **Create**, then **Download JSON**.

Keep that JSON private: it identifies your Google Cloud app.

## 2. Install (once)

Python 3.11 or newer (needed by Streamlit and pandas).

```bash
cd gmail-organiser            # this folder
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## 3. Run

```bash
source venv/bin/activate
streamlit run app.py
```

Your browser opens the app at http://localhost:8501.

1. Upload the JSON from step 1.5.
2. A Google tab opens. Pick your account. On "Google hasn't verified this app", click **Continue**, then **Allow**. (It's your own app, in testing mode.)
3. Pick a page at the top:

**Auto organise**
1. Choose which emails (Inbox, Unread, All mail).
2. Leave **Apply labels in Gmail** off for a dry run that only shows counts, or on to add the labels.
3. Click **Start organising**. The live log and the label table update as it runs. About 1–2 minutes for 20,000 emails, plus about 20 leftover emails a second.
4. At the end, "Senders still unlabelled" lists what no rule placed. Add them under **Custom labels**, or connect Claude.

**Custom labels → Find repeated emails**
1. Choose how many recent emails to scan (about 20 a second) and the minimum repeat count, then click **Scan**.
2. On the **Senders** and **Subject phrases** tabs, tick **Use** on the rows you want and type a **Label** (suggestions are filled in where the rules recognise the sender).
3. Click **Preview counts** to see how many emails each row matches across the whole mailbox, then **Label emails**.

**Custom labels → Create my own labels**
1. Add a row per rule: the **Label**, **Match in** (Sender, Subject, or Anywhere = subject and body), and **Words or phrases** separated by commas, for example `invoice, receipt, payment received` or `hdfcbank.net, alerts@kotak.com`.
2. **Preview counts**, then **Label emails**. Rules you apply are saved in `custom_rules.json` and loaded next time.

Options on both: **One label per email** (on: an email matched by an earlier row skips later rows) and **Move out of the inbox** (archives the labelled emails; move them back in Gmail to undo).

## 4. Connect Claude (optional)

In the sidebar, under **Claude (optional)**:

- **Claude sign-in (recommended):** install the `ant` CLI (https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart), run `ant auth login` in a terminal and approve in the browser, then click **Connect Claude**.
- **API key:** create one at https://platform.claude.com/keys/api-keys and paste it. It's kept only for that browser session.

Claude API usage is billed to your Claude Console organization, separately from any claude.ai plan. Claude receives only senders the rules couldn't place: each sender's address, display name and up to three subject lines, **never email bodies**. It uses Claude Opus 5.5 at low effort, about 60 senders per request.

## Command line (no web page)

```bash
python mail_organiser.py credentials.json                    # preview counts only
python mail_organiser.py credentials.json --apply            # add the labels
python mail_organiser.py credentials.json --apply --claude   # plus Claude (ant auth login or ANTHROPIC_API_KEY)
```

## Privacy and security

- Everything runs on your computer. The app listens only on `localhost` (see `.streamlit/config.toml`), so other devices on your network can't open it.
- Gmail access uses the `gmail.modify` scope, the smallest one that can add labels. The app never deletes or sends email.
- **Never commit** `credentials.json`, `token.json`, `custom_rules.json`, `rules*.json` or `review.csv`. They hold your OAuth secret, your Gmail access token, or details of your mail, and `.gitignore` already excludes them.
- The command line saves your Google sign-in in `token.json` (readable only by you). The web app keeps it in memory for the session only.
- To revoke access at any time: https://myaccount.google.com/permissions. Remove the app there and delete `token.json`.

## Files

| File | What it is |
|---|---|
| `app.py` | Web app entry: Claude sidebar, Gmail sign-in, page navigation |
| `app_pages/guide.py` | This guide, inside the app |
| `app_pages/auto_organise.py` | Auto organise page |
| `app_pages/custom_labels.py` | Custom labels page (find repeated / create my own) |
| `mail_organiser.py` | The engine: rules, Gmail search and labelling, Claude step, command line |
| `test_mail_organiser.py` | Offline tests: `python test_mail_organiser.py` |
| `organise_gmail.py` | Earlier one-file script (rules.json + review.csv workflow) |

To change the built-in categories, edit `CATEGORIES` at the top of `mail_organiser.py`.
