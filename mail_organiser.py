"""Organise any Gmail inbox into labels, with or without Claude.

An email gets the FIRST label that matches, checked in this order:
  1. provider      - sender domain or address        (Gmail search, whole mailbox, fast)
  2. sender words  - words in the sender's name or address, e.g. "HDFC Bank", careers@...
  3. subject       - words and phrases in the subject line
  4. Gmail tab     - Gmail's own Promotions / Social / Updates / Forums sorting
  5. leftovers     - each remaining sender's domain is checked for patterns (hdfcbank, jobsora,
                     .gov, .edu, .bank.in ...); then Claude, if connected, labels the rest;
                     mail from people on Gmail/Outlook/Yahoo... becomes Personal
Tone labels (Action Required, Good News, Bad News) are added on top, from the wording.

Labels are only added: nothing is deleted, archived or marked read.

    streamlit run app.py                                  # web app
    python mail_organiser.py credentials.json             # preview only
    python mail_organiser.py credentials.json --apply     # add the labels
    python mail_organiser.py credentials.json --apply --claude   # plus Claude for leftovers
"""
import json
import re
import sys
import time
from collections import Counter, defaultdict
from email.utils import parseaddr
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

# "from": sender domains/addresses.  "words": whole words in the sender's name or address
# ("from:bank" matches "HDFC Bank <alerts@...>").  "subject": words/phrases in the subject.
CATEGORIES = {
    "Job Applications": {
        "help": "replies about the user's own job applications: recruiters, interviews, assessments, offers, rejections",
        "from": ["myworkday.com", "workday.com", "greenhouse.io", "greenhouse-mail.io", "lever.co", "hire.lever.co",
                 "icims.com", "smartrecruiters.com", "smartrecruiters.net", "ashbyhq.com", "workablemail.com",
                 "workable.com", "bamboohr.com", "successfactors.com", "successfactors.eu", "darwinbox.in",
                 "darwinbox.com", "jobvite.com", "taleo.net", "recruitee.com", "breezy.hr", "freshteam.com",
                 "eightfold.ai", "rippling.com", "applytojob.com", "recruiterflowmail.com", "manatal.com",
                 "amazon.jobs", "zohorecruit.com", "zohorecruit.in", "keka.com", "oraclecloud.com",
                 "hackerrankforwork.com", "codility.com", "hirevue.com", "mettl.com", "imocha.io", "testgorilla.com",
                 "pymetrics.ai", "harver.com", "phenom.com", "avature.net", "jazzhr.com", "teamtailor.com",
                 "personio.com", "personio.de", "pinpointhq.com", "gem.com", "beamery.com", "paradox.ai",
                 "digialm.com", "canditech.io", "talentlyft.com", "hirist.tech", "superset.com", "joinsuperset.com"],
        "words": ["careers", "career", "recruiting", "recruitment", "recruiter", "recruiters", "talent", "hiring",
                  "hr", "humanresources", "jobnotification", "campus", "placement", "placements", "acquisition"],
        "subject": ["your application", "application received", "application for", "thank you for applying",
                    "thanks for applying", "interview", "assessment", "coding test", "online test", "offer letter",
                    "application status", "shortlisted", "candidature", "hiring process", "next steps"],
    },
    "Job Alerts": {
        "help": "automated job listings, job-board digests and 'jobs for you' emails",
        "from": ["jobs-noreply@linkedin.com", "jobalerts-noreply@linkedin.com", "glassdoor.com", "indeed.com",
                 "indeedemail.com", "naukri.com", "monster.com", "monsterindia.com", "foundit.in", "ziprecruiter.com",
                 "wellfound.com", "angel.co", "instahyre.com", "internshala.com", "unstop.com", "unstop.email",
                 "unstop.events", "cutshort.io", "jobrapido.com", "jobrapidoalert.com", "jobsora.com", "talent.com",
                 "simplyhired.com", "dice.com", "careerbuilder.com", "iimjobs.com", "shine.com", "apna.co",
                 "jobs2web.com", "ambitionbox.com", "hirist.com", "jobscan.co", "jobdiagnosis.com", "jobgether.com",
                 "workatastartup.com", "ycombinator.com", "otta.com", "welcometothejungle.com", "remoteok.com",
                 "weworkremotely.com", "resumeworded.com", "jobsms.co", "thequickapply.com", "jooble.org",
                 "adzuna.com", "adzuna.in", "careerjet.com", "reed.co.uk", "totaljobs.com", "stepstone.com",
                 "seek.com.au", "jobstreet.com", "bayt.com", "naukrigulf.com", "timesjobs.com", "freshersworld.com",
                 "hirect.in", "workindia.in", "flexjobs.com", "remotive.com", "builtin.com", "handshake.com",
                 "joinhandshake.com", "levels.fyi", "jobright.ai", "simplify.jobs", "turing.com", "toptal.com",
                 "upwork.com", "fiverr.com", "freelancer.com", "jobdolphin.com", "careerpi.net", "jobpresent.net",
                 "jobslooker.com", "jobhai.com", "updazz.com", "recooty.com"],
        "words": ["jobs", "job", "jobalert", "jobalerts", "joblisting", "joblistings", "vacancies", "vacancy",
                  "openings"],
        "subject": ["job alert", "jobs for you", "new jobs", "jobs matching", "recommended jobs", "is hiring",
                    "hiring now", "job opportunities", "new openings", "job matches"],
    },
    "Finance": {
        "help": "banks, cards, payments, bills, invoices, investments, insurance, loans and taxes",
        "from": ["paypal.com", "stripe.com", "razorpay.com", "paytm.com", "phonepe.com", "wise.com", "revolut.com",
                 "chase.com", "bankofamerica.com", "wellsfargo.com", "citi.com", "citibank.com", "hsbc.com",
                 "hsbc.co.in", "barclays.com", "barclays.co.uk", "lloydsbank.co.uk", "natwest.com", "santander.co.uk",
                 "monzo.com", "starlingbank.com", "n26.com", "icicibank.com", "hdfcbank.net", "hdfcbank.com",
                 "hdfcbank.bank.in", "sbi.co.in", "onlinesbi.sbi", "sbicard.com", "axisbank.com", "axis.bank.in",
                 "kotak.com", "kotak.bank.in", "pnb.bank.in", "pnbindia.in", "idfcfirstbank.com", "indusind.com",
                 "yesbank.in", "bankofbaroda.in", "canarabank.com", "unionbankofindia.co.in", "federalbank.co.in",
                 "aubank.in", "rblbank.com", "americanexpress.com", "aexp.com", "capitalone.com", "discover.com",
                 "usbank.com", "pnc.com", "tdbank.com", "ally.com", "sofi.com", "chime.com", "zerodha.com",
                 "zerodha.net", "groww.in", "upstox.com", "angelone.in", "angelbroking.com", "5paisa.com",
                 "dhan.co", "paytmmoney.com", "smallcase.com", "kuvera.in", "etmoney.com", "indmoney.com",
                 "binance.com", "coinbase.com", "kraken.com", "wazirx.com", "coindcx.com", "robinhood.com",
                 "fidelity.com", "vanguard.com", "schwab.com", "etrade.com", "venmo.com", "cash.app", "cred.club",
                 "mobikwik.com", "amazonpay.in", "experian.com", "transunion.com", "equifax.com", "cibil.com",
                 "nsdl.co.in", "cdslindia.com", "cdslindia.co.in", "nseindia.com", "nse.co.in", "bseindia.com",
                 "camsonline.com", "kfintech.com", "splitwise.com", "scapia.cards", "onecard.app", "slice.it",
                 "policybazaar.com", "lic.in", "licindia.in", "hdfclife.com", "iciciprulife.com", "acko.com",
                 "digit.co.in", "godigit.com", "starhealth.in", "lemonade.com", "geico.com", "progressive.com",
                 "statefarm.com", "quickbooks.com", "intuit.com", "xero.com", "freshbooks.com", "zoho.in",
                 "jio.com", "airtel.in", "airtel.com", "myvi.in", "bsnl.co.in", "actcorp.in", "tatapower.com",
                 "adanielectricity.com", "bescom.co.in", "verizon.com", "att.com", "t-mobile.com", "comcast.net",
                 "xfinity.com", "spectrum.com", "bt.com", "vodafone.co.uk", "truztee.com", "fundingpips.com",
                 "ckycindia.in", "ndml.in", "njindiaonline.com", "pnbrewardz.com"],
        "words": ["bank", "banking", "netbanking", "creditcard", "credit", "card", "cards", "payments", "payment",
                  "billing", "invoice", "invoices", "statement", "statements", "finance", "wallet", "insurance",
                  "mutualfund", "securities", "broking", "trading", "demat", "loan", "loans", "upi", "pay"],
        "subject": ["transaction", "debited", "credited", "account statement", "e-statement", "invoice", "receipt",
                    "payment received", "payment successful", "payment due", "bill", "due date", "emi",
                    "credit card", "upi", "refund", "salary", "tax", "recharge"],
    },
    "Shopping": {
        "help": "orders, shipping, deliveries and store accounts (not pure ads)",
        "from": ["amazon.com", "amazon.in", "amazon.co.uk", "amazon.de", "flipkart.com", "myntra.com", "ajio.com",
                 "meesho.com", "nykaa.com", "ebay.com", "etsy.com", "walmart.com", "target.com", "bestbuy.com",
                 "costco.com", "homedepot.com", "aliexpress.com", "alibaba.com", "temu.com", "shein.com", "ikea.com",
                 "zara.com", "hm.com", "uniqlo.com", "nike.com", "adidas.com", "puma.com", "apple.com", "samsung.com",
                 "swiggy.in", "zomato.com", "ubereats.com", "doordash.com", "grubhub.com", "deliveroo.co.uk",
                 "instacart.com", "blinkit.com", "zeptonow.com", "bigbasket.com", "jiomart.com", "dunzo.in",
                 "tatacliq.com", "croma.com", "reliancedigital.in", "lenskart.com", "decathlon.in", "firstcry.com",
                 "pepperfry.com", "urbanladder.com", "snapdeal.com", "purplle.com", "mamaearth.in", "boat-lifestyle.com",
                 "bewakoof.com", "crepdogcrew.com", "shopify.com", "shopifyemail.com", "wayfair.com", "chewy.com",
                 "bluedart.com", "delhivery.com", "shiprocket.in", "dhl.com", "fedex.com", "ups.com", "usps.com",
                 "royalmail.com", "aftership.com"],
        "words": ["orders", "order", "shop", "shopping", "store", "shipping", "shipment", "delivery", "deliveries",
                  "marketplace", "courier", "tracking"],
        "subject": ["your order", "order confirmed", "order placed", "has shipped", "shipped", "out for delivery",
                    "delivered", "track your package", "return request"],
    },
    "Travel": {
        "help": "flights, trains, hotels, cabs, bookings and trips",
        "from": ["booking.com", "airbnb.com", "expedia.com", "hotels.com", "makemytrip.com", "goibibo.com",
                 "cleartrip.com", "ixigo.com", "easemytrip.com", "yatra.com", "irctc.co.in", "redbus.in", "abhibus.com",
                 "agoda.com", "trip.com", "skyscanner.net", "kayak.com", "tripadvisor.com", "uber.com", "olacabs.com",
                 "rapido.bike", "lyft.com", "bolt.eu", "goindigo.in", "airindia.com", "airindia.in", "vistara.com",
                 "spicejet.com", "akasaair.com", "emirates.com", "qatarairways.com", "etihad.com", "singaporeair.com",
                 "united.com", "delta.com", "aa.com", "southwest.com", "jetblue.com", "britishairways.com",
                 "ryanair.com", "easyjet.com", "lufthansa.com", "airfrance.com", "klm.com", "marriott.com",
                 "hilton.com", "ihg.com", "hyatt.com", "accor.com", "tajhotels.com", "oyorooms.com", "treebo.com",
                 "zoomcar.com", "hertz.com", "avis.com", "trainline.com", "amtrak.com", "eurostar.com"],
        "words": ["travel", "travels", "booking", "bookings", "flights", "flight", "airlines", "airline", "airways",
                  "hotels", "hotel", "reservations", "trip", "trips", "holidays", "railways"],
        "subject": ["boarding pass", "itinerary", "booking confirmed", "booking confirmation", "e-ticket", "pnr",
                    "flight", "check-in", "your trip", "hotel reservation"],
    },
    "Security & Accounts": {
        "help": "sign-in codes, OTPs, password resets, security alerts and new-account emails",
        "from": ["accounts.google.com", "accountprotection.microsoft.com", "account.microsoft.com", "appleid.apple.com",
                 "id.apple.com", "no-reply@google.com", "google-noreply@google.com", "googleone-noreply@google.com",
                 "security@facebookmail.com", "security-noreply@linkedin.com", "verify@twitter.com", "okta.com",
                 "auth0.com", "duo.com", "1password.com", "lastpass.com", "bitwarden.com", "dashlane.com"],
        "words": ["security", "verify", "verification", "otp", "2fa", "login", "signin", "authentication",
                  "password", "identity"],
        "subject": ["verification code", "otp", "one time password", "one-time password", "security alert",
                    "new sign-in", "sign-in attempt", "login attempt", "new login", "password reset",
                    "reset your password", "verify your email", "confirm your email", "verify your account",
                    "2-step", "two-factor", "new device", "welcome to"],
    },
    "Documents": {
        "help": "e-signatures, contracts, certificates and shared documents",
        "from": ["docusign.net", "docusign.com", "hellosign.com", "dropboxsign.com", "echosign.com", "adobesign.com",
                 "adobe.com", "signdesk.com", "digilocker.gov.in", "zohosign.com", "pandadoc.com", "signnow.com",
                 "leegality.com", "dropbox.com", "box.com", "wetransfer.com", "drive-shares-noreply@google.com",
                 "drive-shares-dm-noreply@google.com", "docs.google.com", "scribd.com"],
        "words": ["docs", "documents", "esign", "signature", "contracts"],
        "subject": ["please sign", "signed document", "document shared", "shared with you", "certificate",
                    "contract", "agreement"],
    },
    "Government": {
        "help": "government, tax office, ID, passport and public services",
        "from": ["gov.in", "nic.in", "uidai.gov.in", "incometax.gov.in", "epfindia.gov.in", "gov.uk", "irs.gov",
                 "usa.gov", "ssa.gov", "passportindia.gov.in", "gst.gov.in", "eci.gov.in", "europa.eu",
                 "canada.ca", "gc.ca", "mygov.in", "umang.gov.in", "parivahan.gov.in"],
        "words": ["gov", "government", "ministry", "municipal", "municipality", "election", "embassy", "consulate"],
        "subject": ["aadhaar", "pan card", "income tax return", "itr", "passport", "gst", "epf", "uan", "visa"],
    },
    "Learning": {
        "help": "courses, coding practice, schools, universities, webinars and certifications",
        "from": ["coursera.org", "udemy.com", "edx.org", "khanacademy.org", "codecademy.com", "pluralsight.com",
                 "datacamp.com", "leetcode.com", "hackerrank.com", "hackerearth.com", "geeksforgeeks.org",
                 "kaggle.com", "codingninjas.com", "scaler.com", "upgrad.com", "simplilearn.com", "greatlearning.in",
                 "mygreatlearning.com", "nptel.ac.in", "swayam.gov.in", "duolingo.com", "deeplearning.ai",
                 "freecodecamp.org", "brilliant.org", "skillshare.com", "udacity.com", "takeuforward.org",
                 "courses.nvidia.com", "onwingspan.com", "codechef.com", "codeforces.com", "educative.io",
                 "frontendmasters.com", "egghead.io", "linkedinlearning.com", "masterclass.com", "byjus.com",
                 "unacademy.com", "physicswallah.live", "vedantu.com", "chegg.com", "quizlet.com", "grammarly.com",
                 "classroom.google.com", "instructure.com", "canvaslms.com", "blackboard.com", "moodle.org",
                 "interviewbit.com", "algoexpert.io", "neetcode.io", "exercism.org", "topcoder.com", "devpost.com",
                 "mlh.io", "analyticsvidhya.com", "towardsdatascience.com", "fast.ai", "edureka.co", "intellipaat.com"],
        "words": ["academy", "learn", "learning", "courses", "course", "university", "college", "school", "edu",
                  "education", "classroom", "training", "institute", "tutor", "bootcamp", "webinar"],
        "subject": ["course", "webinar", "workshop", "bootcamp", "certification", "lesson", "learning path",
                    "masterclass", "live class", "contest", "hackathon"],
    },
    "Dev & Tech": {
        "help": "developer tools, cloud, SaaS products, AI tools and their billing or usage emails",
        "from": ["github.com", "gitlab.com", "bitbucket.org", "atlassian.com", "atlassian.net", "slack.com",
                 "notion.so", "notion.com", "mail.notion.so", "vercel.com", "netlify.com", "heroku.com",
                 "railway.app", "render.com", "fly.io", "supabase.com", "supabase.io", "firebase.google.com",
                 "googlecloud@google.com", "cloud.google.com", "aws.amazon.com", "amazonaws.com", "azure.com",
                 "microsoft.com", "digitalocean.com", "linode.com", "cloudflare.com", "docker.com", "npmjs.com",
                 "pypi.org", "openai.com", "anthropic.com", "claude.com", "huggingface.co", "replit.com",
                 "figma.com", "postman.com", "mongodb.com", "planetscale.com", "neon.tech", "redis.com",
                 "stackoverflow.com", "stackexchange.com", "sentry.io", "datadoghq.com", "newrelic.com",
                 "grafana.com", "zoom.us", "calendly.com", "perplexity.ai", "cursor.com", "cursor.sh",
                 "linear.app", "langchain.com", "langchain.dev", "openrouter.ai", "lovable.dev", "bolt.new",
                 "reclaim.ai", "fireflies.ai", "fathom.video", "otter.ai", "jetbrains.com", "nvidia.com",
                 "oracle.com", "cloud.oracle.com", "ngrok.com", "twilio.com", "sendgrid.net", "mailgun.com",
                 "zapier.com", "make.com", "n8n.io", "airtable.com", "canva.com", "miro.com", "trello.com",
                 "asana.com", "monday.com", "clickup.com", "hubspot.com", "salesforce.com", "intercom.io",
                 "godaddy.com", "namecheap.com", "hostinger.com", "squarespace.com", "wix.com", "wordpress.com",
                 "expo.dev", "codesandbox.io", "glitch.com", "anaconda.com", "wandb.ai", "pinecone.io",
                 "groq.com", "mistral.ai", "cohere.com", "deepseek.com", "x.ai", "gemini.google.com",
                 "google-gemini-noreply@google.com", "type.ai", "mermaid.ai", "telnyx.com", "slickplan.com",
                 "cosmos.so", "rocket.new", "expertshub.ai", "kekamail.com", "flytbase.com", "micro1.io",
                 "micro1.ai", "kwikpic.co", "loom.com", "descript.com", "elevenlabs.io", "midjourney.com"],
        "words": ["github", "developer", "developers", "devops", "engineering", "api", "cloud", "deploy", "builds"],
        "subject": ["pull request", "merge request", "build failed", "deployment", "deployed", "api key",
                    "invoice for your", "usage alert", "billing alert", "release notes", "changelog"],
    },
    "Entertainment": {
        "help": "streaming, music, games, movies, events and tickets",
        "from": ["netflix.com", "spotify.com", "primevideo.com", "hotstar.com", "disneyplus.com", "jiocinema.com",
                 "jiohotstar.com", "sonyliv.com", "zee5.com", "hulu.com", "hbomax.com", "max.com", "peacocktv.com",
                 "paramountplus.com", "crunchyroll.com", "steampowered.com", "epicgames.com", "playstation.com",
                 "xbox.com", "nintendo.com", "riotgames.com", "ea.com", "ubisoft.com", "twitch.tv",
                 "bookmyshow.com", "district.in", "paytminsider.com", "ticketmaster.com", "eventbrite.com",
                 "audible.com", "gaana.com", "jiosaavn.com", "wynk.in", "soundcloud.com", "pocketfm.com",
                 "kukufm.com", "dream11.com", "mpl.live", "chess.com", "lichess.org"],
        "words": ["music", "movies", "movie", "games", "gaming", "tv", "streaming", "podcast", "cinema", "tickets"],
        "subject": ["now streaming", "new episode", "watch now", "tickets", "playlist"],
    },
    "Health": {
        "help": "doctors, pharmacies, labs, fitness and wellness apps",
        "from": ["practo.com", "apollo247.com", "apollohospitals.com", "1mg.com", "tata1mg.com", "pharmeasy.in",
                 "healthifyme.com", "cult.fit", "curefit.com", "fitbit.com", "strava.com", "myfitnesspal.com",
                 "netmeds.com", "medibuddy.in", "headspace.com", "calm.com", "zocdoc.com", "onemedical.com",
                 "cvs.com", "walgreens.com", "lalpathlabs.com", "thyrocare.com", "redcliffelabs.com",
                 "healthians.com", "fittr.com", "whoop.com", "ouraring.com", "noom.com", "garmin.com"],
        "words": ["health", "healthcare", "clinic", "hospital", "hospitals", "pharmacy", "medical", "wellness",
                  "fitness", "gym", "doctor", "diagnostics", "labs"],
        "subject": ["appointment", "prescription", "lab report", "health checkup", "doctor"],
    },
    "Social": {
        "help": "social networks, dating apps, communities and their notifications",
        "from": ["linkedin.com", "facebookmail.com", "instagram.com", "x.com", "twitter.com", "reddit.com",
                 "redditmail.com", "quora.com", "pinterest.com", "discord.com", "tiktok.com", "snapchat.com",
                 "medium.com", "youtube.com", "hinge.co", "tinder.com", "gotinder.com", "bumble.com",
                 "theleague.com", "meetup.com", "lu.ma", "luma-mail.com", "telegram.org", "whatsapp.com",
                 "threads.net", "mastodon.social", "bsky.app", "tumblr.com", "nextdoor.com", "strava.app",
                 "goodreads.com", "letterboxd.com", "producthunt.com", "indiehackers.com", "dev.to", "hashnode.com",
                 "peerlist.io", "topmate.io", "clubhouse.com", "slack-redir.net", "skype.com", "kooapp.com",
                 "sharechat.com"],
        "words": ["community", "social", "friends"],
        "subject": ["mentioned you", "tagged you", "commented on", "replied to", "new follower", "friend request",
                    "connection request", "invited you", "message from", "viewed your profile"],
    },
    "Newsletters": {
        "help": "newsletters, digests, blogs and news briefings",
        "from": ["substack.com", "beehiiv.com", "mcsv.net", "mailchimpapp.net", "convertkit.com", "kit.com",
                 "buttondown.email", "ghost.io", "morningbrew.com", "tldrnewsletter.com", "theneurondaily.com",
                 "hackernewsletter.com", "every.to", "medium.email", "theverge.com", "techcrunch.com", "wired.com",
                 "nytimes.com", "washingtonpost.com", "wsj.com", "ft.com", "economist.com", "bloomberg.com",
                 "reuters.com", "theguardian.com", "bbc.co.uk", "cnn.com", "axios.com", "politico.com",
                 "thehindu.com", "indiatimes.com", "hindustantimes.com", "livemint.com", "moneycontrol.com",
                 "economictimes.com", "inc42.com", "yourstory.com", "finshots.in", "thekenweb.com", "the-ken.com",
                 "bensbites.co", "therundown.ai", "superhuman.ai", "lennysnewsletter.com", "quartz.com", "qz.com"],
        "words": ["newsletter", "newsletters", "digest", "news", "weekly", "daily", "editor", "editorial",
                  "briefing", "bulletin", "magazine"],
        "subject": ["newsletter", "digest", "weekly roundup", "this week in", "daily brief", "edition"],
    },
    "Promotions": {
        "help": "marketing, sales, offers, discounts and other ads",
        "from": [],
        "words": ["offers", "offer", "deals", "deal", "promo", "promotions", "promotion", "marketing", "rewards",
                  "coupons", "discount"],
        "subject": ["sale", "discount", "coupon", "deals", "cashback", "flat off", "limited time",
                    "exclusive offer", "free shipping", "black friday", "cyber monday", "last chance",
                    "special offer", "save up to"],
    },
}

# Gmail's own tabs, for whatever the rules above did not catch.
GMAIL_TABS = [
    ("Promotions", "category:promotions"),
    ("Social", "category:social"),
    ("Updates", "category:updates"),
    ("Forums", "category:forums"),
]
EXTRA_HELP = {
    "Updates": "automated notifications, receipts and account updates that fit nothing above",
    "Forums": "mailing lists, Google Groups and discussion forums",
    "Personal": "a real person writing directly, not a company or an automated system",
}
LABELS = list(CATEGORIES) + ["Updates", "Forums", "Personal"]

# Domain endings that give the category away even when the domain is unknown.
DOMAIN_ENDINGS = [
    ("Government", (".gov", ".gov.in", ".nic.in", ".gov.uk", ".gc.ca", ".gov.au", ".mil")),
    ("Learning", (".edu", ".edu.in", ".ac.in", ".ac.uk", ".edu.au", ".school")),
    ("Finance", (".bank", ".bank.in", ".insurance")),
]
# Personal mail providers: senders here are grouped by full address, and become "Personal" if nothing else fits.
FREEMAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.co.uk", "ymail.com", "outlook.com",
            "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me",
            "protonmail.com", "pm.me", "zoho.com", "zohomail.in", "yandex.com", "gmx.com", "gmx.de", "mail.com",
            "rediffmail.com", "tutanota.com", "fastmail.com"}

# Tone labels: added on top of the category label, from the wording of the email.
TONES = [
    ("Action Required", 'subject:("action required" OR urgent OR "final notice" OR "final reminder" OR overdue '
                        'OR "past due" OR "payment failed" OR "payment declined" OR suspended OR deactivated '
                        'OR "expires today" OR "expiring soon" OR unauthorized OR suspicious OR "respond by")'),
    ("Good News", 'subject:(congratulations OR congrats OR selected OR shortlisted OR approved OR "offer letter" '
                  'OR "you\'re in" OR successful OR accepted OR "welcome aboard")'),
    ("Bad News", '"regret to inform" OR "not moving forward" OR "will not be moving forward" '
                 'OR "decided to move forward with other candidates" OR "unable to offer" '
                 'OR "not been selected" OR subject:(rejected OR unsuccessful OR declined OR "application update")'),
]

def _brand_stems():
    """{"glassdoor": "Job Alerts", ...}: first part of each known domain, kept only if one category owns it."""
    owners = defaultdict(set)
    for label, rule in CATEGORIES.items():
        for d in rule["from"]:
            owners[d.rsplit("@", 1)[-1].split(".")[0]].add(label)
    return {s: next(iter(o)) for s, o in owners.items() if len(s) >= 6 and len(o) == 1}


BRAND_STEMS = _brand_stems()
CLAUDE_MODEL = "claude-opus-5-5"


def _terms(field, terms):
    quoted = [f'"{t}"' if " " in t else t for t in terms]
    return f"{field}:(" + " OR ".join(quoted) + ")"


def build_plan(chunk=25):
    """[(label, gmail_query)] in priority order: providers, sender words, subjects, then Gmail tabs."""
    plan = []
    for key, field in (("from", "from"), ("words", "from"), ("subject", "subject")):
        for name, rule in CATEGORIES.items():
            terms = rule[key]
            plan += [(name, _terms(field, terms[i:i + chunk])) for i in range(0, len(terms), chunk)]
    return plan + GMAIL_TABS


def sender_key(from_header):
    """("hdfcbank.net", "HDFC Bank") - or the full address for people on Gmail, Outlook and similar."""
    name, address = parseaddr(from_header)
    address = address.lower()
    domain = address.rsplit("@", 1)[-1] if "@" in address else ""
    return (address if domain in FREEMAIL else domain or "(unknown)"), name


def guess_label(key, name):
    """Label from patterns in an unknown sender's domain and name, or None."""
    domain = key.rsplit("@", 1)[-1]
    for label, endings in DOMAIN_ENDINGS:
        if domain.endswith(endings):
            return label
    text = f"{key} {name}".lower()
    compact = re.sub(r"[^a-z0-9]", "", text)
    words = set(re.findall(r"[a-z0-9]+", text))
    for label, rule in CATEGORIES.items():
        for w in rule["words"]:
            # ponytail: substring match for words of 5+ letters (catches "hdfcbank", "jobsora"), whole word for short ones
            if (w in compact) if len(w) >= 5 else (w in words):
                return label
    for stem, label in BRAND_STEMS.items():  # e.g. "naukri" in "naukrialerts.in"
        if stem in compact:
            return label
    if domain in FREEMAIL:
        return "Personal"
    return None


def claude_labels(client, senders, chunk=60):
    """Ask Claude to label unknown senders. senders: {key: (name, [subjects])}. Yields progress; returns {key: label}."""
    guide = "\n".join(f"- {n}: {r['help']}" for n, r in CATEGORIES.items())
    guide += "\n" + "\n".join(f"- {n}: {h}" for n, h in EXTRA_HELP.items())
    system = (
        "You sort email senders into Gmail labels. Each line of the user's message is one sender: its domain or "
        "address, its display name, then up to three recent subject lines. Pick the one label that fits most of "
        "that sender's mail.\n\nLabels:\n" + guide + "\n- Other: none of the above fits.\n\n"
        "Return every sender, with the sender text copied exactly as given before the first ' | '."
    )
    schema = {
        "type": "object",
        "properties": {"results": {"type": "array", "items": {
            "type": "object",
            "properties": {"sender": {"type": "string"}, "label": {"type": "string", "enum": LABELS + ["Other"]}},
            "required": ["sender", "label"], "additionalProperties": False}}},
        "required": ["results"], "additionalProperties": False,
    }
    keys, found = list(senders), {}
    for s in range(0, len(keys), chunk):
        part = keys[s:s + chunk]
        lines = "\n".join(f"{k} | {senders[k][0]} | " + " || ".join(senders[k][1][:3]) for k in part)
        response = client.beta.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            system=system,
            messages=[{"role": "user", "content": lines}],
        )
        note = None
        if response.stop_reason == "refusal":
            note = "Claude declined this batch"
        else:
            try:
                text = next(b.text for b in response.content if b.type == "text")
                for r in json.loads(text)["results"]:
                    if r["sender"] in senders and r["label"] != "Other":
                        found[r["sender"]] = r["label"]
            except (StopIteration, json.JSONDecodeError, KeyError):
                note = f"Claude's answer for this batch couldn't be read (stop reason: {response.stop_reason})"
        yield {"event": "claude", "done": min(s + chunk, len(keys)), "of": len(keys), "note": note}
    return found


def login(client_config, token_file=None):
    """Sign in with a Desktop-app OAuth client (the JSON from Google Cloud Console). Opens a browser tab."""
    creds = None
    if token_file and Path(token_file).exists():
        creds = Credentials.from_authorized_user_file(token_file, SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
    if not creds or not creds.valid:
        if "installed" not in client_config:
            raise ValueError(
                "This credentials file is not a 'Desktop app' OAuth client (Google would reject it with "
                "redirect_uri_mismatch). In Google Cloud Console > APIs & Services > Credentials, create an "
                "OAuth client ID of type 'Desktop app', download its JSON and upload that instead."
            )
        creds = InstalledAppFlow.from_client_config(client_config, SCOPES).run_local_server(port=0)
    if token_file:  # holds a Gmail refresh token: readable by this user only
        token = Path(token_file)
        token.touch(mode=0o600)
        token.chmod(0o600)
        token.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds)


def search(gmail, query):
    ids, page = [], None
    while True:
        res = gmail.users().messages().list(userId="me", q=query, maxResults=500, pageToken=page).execute(num_retries=5)
        ids += [m["id"] for m in res.get("messages", [])]
        page = res.get("nextPageToken")
        if not page:
            return ids


def fetch_headers(gmail, ids, batch=20, pause=1.0):
    """{id: (from, subject)}, 20 per batch request. Yields progress; Gmail throttles faster rates."""
    out, todo = {}, list(ids)
    for _ in range(6):
        failed = []

        def got(rid, resp, err):
            if err:
                failed.append(rid)
                return
            h = {x["name"].lower(): x["value"] for x in resp["payload"].get("headers", [])}
            out[rid] = (h.get("from", ""), h.get("subject", ""))

        for s in range(0, len(todo), batch):
            req = gmail.new_batch_http_request(callback=got)
            for i in todo[s:s + batch]:
                req.add(gmail.users().messages().get(userId="me", id=i, format="metadata",
                                                      metadataHeaders=["From", "Subject"]), request_id=i)
            req.execute()
            time.sleep(pause)
            yield {"event": "fetch", "done": len(out), "of": len(ids)}
        if not failed:
            break
        todo, pause = failed, pause * 2
    return out


def labeller(gmail, apply, archive=False):
    """add_label(name, ids): adds the label (creating it if needed); with archive, also takes the emails out of
    the inbox. Does nothing when apply is False."""
    label_ids = {}
    if apply:
        label_ids = {l["name"]: l["id"] for l in gmail.users().labels().list(userId="me").execute()["labels"]}

    def add_label(name, ids):
        if not apply or not ids:
            return
        if name not in label_ids:
            label_ids[name] = gmail.users().labels().create(userId="me", body={"name": name}).execute()["id"]
        body = {"addLabelIds": [label_ids[name]]}
        if archive:
            body["removeLabelIds"] = ["INBOX"]
        for s in range(0, len(ids), 1000):
            gmail.users().messages().batchModify(userId="me", body={"ids": ids[s:s + 1000], **body}).execute(
                num_retries=5)

    return add_label


def organise(gmail, apply=False, scope="in:inbox", deep=3000, claude=None):
    """Yields progress events (dicts with an "event" key) while it labels the mail in `scope`.

    deep:   how many leftover emails to look at sender by sender after the search rules (0 = skip).
    claude: an anthropic.Anthropic client, to label leftover senders the patterns can't place.
    """
    base = f"{scope} -from:me"
    yield {"event": "counting"}
    total = len(search(gmail, base))
    yield {"event": "start", "total": total}

    add_label = labeller(gmail, apply)
    done, counts = set(), Counter()
    plan = build_plan()
    for step, (name, query) in enumerate(plan, 1):
        new = [i for i in search(gmail, f"({query}) {base}") if i not in done]
        done.update(new)
        counts[name] += len(new)
        add_label(name, new)
        yield {"event": "rule", "step": step, "steps": len(plan), "label": name, "query": query,
               "new": len(new), "done": len(done), "total": total, "counts": dict(counts)}

    tones = {}
    for name, query in TONES:
        ids = search(gmail, f"({query}) {base}")
        tones[name] = len(ids)
        add_label(name, ids)
        yield {"event": "tone", "label": name, "count": len(ids)}

    rest = [i for i in search(gmail, base) if i not in done]
    headers = (yield from fetch_headers(gmail, rest[:deep])) if deep and rest else {}

    by_sender = defaultdict(list)  # sender key -> email ids
    senders = {}  # sender key -> (display name, [subjects])
    for i, (frm, subject) in headers.items():
        key, name = sender_key(frm)
        by_sender[key].append(i)
        senders.setdefault(key, (name, []))[1].append(subject)

    decided = {k: label for k in senders if (label := guess_label(k, senders[k][0])) and label != "Personal"}
    yield {"event": "patterns", "senders": len(senders), "matched": len(decided)}

    if claude is not None:
        unknown = {k: v for k, v in senders.items() if k not in decided}
        if unknown:
            decided.update((yield from claude_labels(claude, unknown)))

    for k in senders:  # people on Gmail/Outlook/... that nothing else placed
        if k not in decided and guess_label(k, senders[k][0]) == "Personal":
            decided[k] = "Personal"

    groups = defaultdict(list)
    for k, label in decided.items():
        groups[label] += by_sender[k]
    for label, ids in groups.items():
        add_label(label, ids)
        done.update(ids)
        counts[label] += len(ids)
    if groups:
        yield {"event": "leftovers", "labelled": sum(map(len, groups.values())), "counts": dict(counts),
               "done": len(done), "total": total}

    unmatched = [i for i in rest if i not in done]
    leftover = Counter({k: len(by_sender[k]) for k in senders if k not in decided})
    yield {"event": "end", "total": total, "labelled": len(done), "unmatched": len(unmatched),
           "counts": dict(counts), "tones": tones, "leftover": leftover.most_common(50), "applied": apply,
           "used_claude": claude is not None}


# ---------- Custom labels: find repeated senders/phrases, or the user's own rules ----------

CUSTOM_RULES_FILE = Path("custom_rules.json")
MATCH_FIELDS = {"Sender": "from", "Subject": "subject", "Anywhere": ""}
_STOPWORDS = set("""a an and or the of to in on for with at by from as is are was were be been it its this that these
those we our you your i me my he she they them his her their re fw fwd new now has have had do does did not no yes
here there what how why when who will can just get got up out more all any some into over off than so very also via
about after before only one two us am pm""".split())
_PROVIDER_LABEL = {}
for _label, _rule in CATEGORIES.items():
    for _d in _rule["from"]:
        _PROVIDER_LABEL.setdefault(_d, _label)


def clean_label(name):
    """A label name Gmail will accept, or "" if there is nothing usable."""
    name = re.sub(r"\s+", " ", str(name or "")).strip().strip("/").strip()
    return "" if name.upper() in {"INBOX", "SPAM", "TRASH", "SENT", "DRAFT", "STARRED", "IMPORTANT", "UNREAD"} \
        else name[:225]


def rule_query(match, text):
    """Gmail query for one custom rule, or None. match: "Sender", "Subject" or "Anywhere".
    text: comma-separated words, phrases or addresses. Every term is quoted, so typed text is always matched as
    text and never read as a Gmail operator (in:trash, -label:x, OR ...)."""
    parts = [re.sub(r'["(){}]', " ", p).strip() for p in str(text or "").split(",")]
    parts = [re.sub(r"\s+", " ", p) for p in parts if p.strip()]
    if not parts or match not in MATCH_FIELDS:
        return None
    inner = " OR ".join(f'"{p}"' for p in parts)
    field = MATCH_FIELDS[match]
    return f"{field}:({inner})" if field else f"({inner})"


def suggest_label(key, name):
    """Built-in suggestion for a sender: a known provider's category, else the domain-pattern guess."""
    return _PROVIDER_LABEL.get(key) or _PROVIDER_LABEL.get(key.rsplit("@", 1)[-1]) or guess_label(key, name) or ""


def repeated_phrases(subjects, min_count=3, top=150):
    """[(phrase, count)] of 1-3 word phrases that repeat across subject lines, most frequent first."""
    counts = Counter()
    for subject in subjects:
        words = [w for w in re.findall(r"[a-z][a-z0-9'&+-]*", subject.lower()) if len(w) > 1]
        grams = set()
        for n in (1, 2, 3):
            for i in range(len(words) - n + 1):
                g = words[i:i + n]
                if g[0] in _STOPWORDS or g[-1] in _STOPWORDS or (n == 1 and len(g[0]) < 4):
                    continue
                grams.add(" ".join(g))
        counts.update(grams)  # a phrase counts once per email
    found = [(p, c) for p, c in counts.items() if c >= min_count]
    # Drop a phrase when a longer phrase containing it repeats almost as often ("job" vs "job alert").
    longer = sorted(found, key=lambda pc: -len(pc[0]))
    kept = [(p, c) for p, c in found
            if not any(len(q) > len(p) and p in q and qc >= 0.9 * c for q, qc in longer)]
    return sorted(kept, key=lambda pc: -pc[1])[:top]


def scan_repeats(gmail, scope="in:inbox", limit=3000, min_count=3):
    """Read the newest `limit` emails' senders and subjects. Yields progress events; returns
    (senders, phrases): senders = [{"key", "name", "count", "subjects"}], phrases = [(phrase, count)]."""
    yield {"event": "listing"}
    ids = search(gmail, f"{scope} -from:me")[:limit]
    headers = yield from fetch_headers(gmail, ids)
    senders = {}
    for frm, subject in headers.values():
        key, name = sender_key(frm)
        s = senders.setdefault(key, {"key": key, "name": name, "count": 0, "subjects": []})
        s["count"] += 1
        if len(s["subjects"]) < 3 and subject not in s["subjects"]:
            s["subjects"].append(subject)
    ranked = sorted((s for s in senders.values() if s["count"] >= min_count), key=lambda s: -s["count"])
    return ranked, repeated_phrases([subj for _, subj in headers.values()], min_count)


def apply_custom(gmail, rules, scope="in:inbox", apply=True, first_match=True, archive=False):
    """rules: [(label, gmail_query)] searched over the whole of `scope`. Yields a "custom" event per rule, then
    "custom_end". With first_match, an email matched by an earlier rule is not given a later rule's label."""
    base = f"{scope} -from:me"
    add_label = labeller(gmail, apply, archive)
    done, results = set(), []
    for n, (label, query) in enumerate(rules, 1):
        ids = search(gmail, f"({query}) {base}")
        new = [i for i in ids if i not in done] if first_match else ids
        done.update(new)
        add_label(label, new)
        results.append({"Label": label, "Rule": query, "Emails": len(new)})
        yield {"event": "custom", "step": n, "steps": len(rules), "label": label, "count": len(new)}
    yield {"event": "custom_end", "results": results, "labelled": len(done), "applied": apply}


def load_custom_rules():
    """[{"label", "match", "text"}] saved by earlier runs (custom_rules.json), or []."""
    try:
        rules = json.loads(CUSTOM_RULES_FILE.read_text(encoding="utf-8"))
        return [r for r in rules if isinstance(r, dict) and {"label", "match", "text"} <= r.keys()]
    except (OSError, ValueError):
        return []


def save_custom_rules(new_rules):
    """Merge rules into custom_rules.json (same match + text replaces the old label)."""
    merged = {(r["match"], r["text"]): r for r in load_custom_rules() + list(new_rules)}
    CUSTOM_RULES_FILE.write_text(json.dumps(list(merged.values()), indent=2), encoding="utf-8")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    client_config = json.loads(Path(sys.argv[1]).read_text())
    gmail = login(client_config, token_file="token.json")
    claude = None
    if "--claude" in sys.argv:
        import anthropic  # signs in with `ant auth login` or ANTHROPIC_API_KEY
        claude = anthropic.Anthropic()
    for ev in organise(gmail, apply="--apply" in sys.argv, claude=claude):
        kind = ev["event"]
        if kind == "start":
            print(f"{ev['total']} emails to organise")
        elif kind == "rule" and ev["new"]:
            print(f"[{ev['step']}/{ev['steps']}] {ev['label']:20} +{ev['new']:6}  ({ev['done']}/{ev['total']})")
        elif kind == "tone":
            print(f"tone  {ev['label']:20} {ev['count']}")
        elif kind == "fetch" and (ev["done"] % 200 < 20 or ev["done"] == ev["of"]):
            print(f"reading leftover senders {ev['done']}/{ev['of']}")
        elif kind == "patterns":
            print(f"{ev['matched']} of {ev['senders']} leftover senders matched by domain patterns")
        elif kind == "claude":
            print(f"Claude: {ev['done']}/{ev['of']} senders" + (f" ({ev['note']})" if ev["note"] else ""))
        elif kind == "end":
            print(f"\nLabelled {ev['labelled']} of {ev['total']}, unmatched {ev['unmatched']}")
            for key, n in ev["leftover"][:20]:
                print(f"  {n:4}  {key}")
            if not ev["applied"]:
                print("Preview only. Run with --apply to add the labels.")


if __name__ == "__main__":
    main()
