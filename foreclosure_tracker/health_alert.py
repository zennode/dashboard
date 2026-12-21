"""Email an alert when a source the tracker reads breaks, or when a whole run fails.

The tracker calls check() at the end of every run with the Source Health rows. A source
is a problem when
  - it errors (the site is down, refuses us, or the reader crashed), or
  - it used to return listings and now returns none several runs in a row, which
    usually means the site changed its layout and the reader no longer finds anything.
A problem must show up on two runs in a row before it is emailed (one-off timeouts are
common). After that you get
  - one email when a new problem appears (listing everything still broken),
  - at most one reminder a day while anything stays broken, and
  - one "fixed" email when everything you were told about works again.
If the whole run crashes, the workflow calls `python health_alert.py --run-failed URL`.

Blocked sites (config `blocked:`) are known and never alerted.
Memory lives in state/alerts.json, which the workflow keeps with the rest of the state.

Environment: GMAIL_APP_PASSWORD (as for the Friday email), EMAIL_FROM / EMAIL_TO
(default zennode@gmail.com), RUN_URL (a link to the run's log, set by the workflow).
"""

import argparse
import html
import json
import logging
import os
import re
import smtplib
import sys
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from zoneinfo import ZoneInfo

log = logging.getLogger("health_alert")
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state", "alerts.json")
EASTERN = ZoneInfo("America/New_York")

TITLE = "Foreclosure Tracker Source Alert"
GRADIENT = "linear-gradient(135deg,#1e3a5f,#2d5a8e)"
SHEET_URL = "https://docs.google.com/spreadsheets/d/1jURtqtgCVPJKUb1nPgAya-gLPw86Tzw9OeCBxhlvZhk"

ERROR_RUNS = 2          # runs in a row with an error before emailing
EMPTY_RUNS = 3          # runs in a row with nothing, from a source that had listings
EMPTY_MIN_BEFORE = 3    # ...and had at least this many the last time it worked
REMIND_HOURS = 24
RUN_SOURCE = "Tracker run"


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def _problem(h, mem):
    """Update one source's memory from its health row; return the problem text or ''."""
    result, count = h.get("Result"), int(h.get("Listings In Our Towns") or 0)
    if result == "ERROR":
        mem["errors"] = mem.get("errors", 0) + 1
        mem["empty"] = 0
        if mem["errors"] >= ERROR_RUNS:
            return f"Error: {h.get('Note') or 'unknown error'}"
        return ""
    mem["errors"] = 0
    if result != "OK":  # BLOCKED: known, read by hand
        mem["empty"] = 0
        return ""
    if count:
        mem["empty"], mem["last_count"], mem["last_good"] = 0, count, h.get("Last Run (ET)", "")
        return ""
    mem["empty"] = mem.get("empty", 0) + 1
    if mem["empty"] >= EMPTY_RUNS and mem.get("last_count", 0) >= EMPTY_MIN_BEFORE:
        return (f"Returned no listings for {mem['empty']} runs in a row; it had "
                f"{mem['last_count']} on {mem.get('last_good') or 'an earlier run'}. "
                "The site may have changed its layout - check it and the reader.")
    return ""


def evaluate(health, data, now):
    """Return (problems, new, fixed): problems is {source: (text, url)}."""
    sources = data.setdefault("sources", {})
    problems = {}
    seen = set()
    for h in health:
        if not h:
            continue
        name = h["Source"]
        seen.add(name)
        mem = sources.setdefault(name, {})
        text = _problem(h, mem)
        if text:
            mem.setdefault("since", now)
            problems[name] = (text, h.get("URL", ""))
        else:
            mem.pop("since", None)
    # Sources removed from the config stop counting.
    for name in list(sources):
        if name not in seen and name != RUN_SOURCE:
            sources.pop(name)
    run = sources.get(RUN_SOURCE, {})
    if run.get("failures", 0) >= ERROR_RUNS:
        problems[RUN_SOURCE] = (f"The whole tracker run failed {run['failures']} times in a row - "
                                "the sheet is not being updated.", run.get("url", ""))
    alerted = set(data.get("alerted", []))
    new = sorted(set(problems) - alerted)
    fixed = sorted(alerted - set(problems))
    return problems, new, fixed


def build(problems, new, fixed, sources, run_url):
    """The alert email: (subject, html)."""
    def e(v):
        return html.escape(str(v or ""))

    rows = []
    for name in sorted(problems, key=lambda n: (n not in new, n)):
        text, url = problems[name]
        tag = ('<span style="background:#c0392b;color:#fff;border-radius:3px;padding:1px 6px;'
               'font-size:11px">NEW</span> ' if name in new else "")
        link = f'<a href="{e(url)}" style="color:#2d5a8e">{e(name)}</a>' if url else e(name)
        since = sources.get(name, {}).get("since", "")
        rows.append(f'<tr><td style="padding:8px;border-bottom:1px solid #e5e7eb;vertical-align:top">{tag}{link}</td>'
                    f'<td style="padding:8px;border-bottom:1px solid #e5e7eb">{e(text)}</td>'
                    f'<td style="padding:8px;border-bottom:1px solid #e5e7eb;white-space:nowrap">{e(since)}</td></tr>')
    if problems:
        table = ('<table style="width:100%;border-collapse:collapse;font-size:14px">'
                 '<tr style="background:#eef2f7"><th style="padding:8px;text-align:left">Source</th>'
                 '<th style="padding:8px;text-align:left">Problem</th>'
                 '<th style="padding:8px;text-align:left">Since (ET)</th></tr>' + "".join(rows) + "</table>")
        lead = (f"{len(problems)} source{'s are' if len(problems) != 1 else ' is'} not being read correctly. "
                "Until they are fixed, sales from them may be missing or out of date on the sheet.")
    else:
        table = ('<table style="width:100%;border-collapse:collapse;font-size:14px"><tr>'
                 '<td style="padding:8px;background:#e8f5e9">Everything is being read normally again.</td></tr></table>')
        lead = "All clear."
    fixed_html = ""
    if fixed:
        fixed_html = ('<p style="margin:16px 0 0"><b>Working again:</b> ' + ", ".join(e(f) for f in fixed) + "</p>")
    links = f'<a href="{SHEET_URL}" style="color:#2d5a8e">Source Health tab</a>'
    if run_url:
        links += f' &middot; <a href="{e(run_url)}" style="color:#2d5a8e">this run\'s log</a>'
    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;max-width:720px;margin:0 auto;color:#1f2937">'
        f'<div style="background:{GRADIENT};color:#fff;padding:20px;border-radius:8px 8px 0 0">'
        f'<div style="font-size:20px;font-weight:bold">{TITLE}</div>'
        f'<div style="font-size:14px;opacity:.9;margin-top:4px">{e(lead)}</div></div>'
        f'<div style="padding:16px;border:1px solid #e5e7eb;border-top:0;border-radius:0 0 8px 8px">'
        f'{table}{fixed_html}'
        '<p style="margin:16px 0 0;font-size:13px;color:#6b7280">Ask Claude to look into it and fix the reader. '
        f'{links}</p></div></div>')
    if new:
        subject = f"Tracker alert: {', '.join(new[:3])}{' and more' if len(new) > 3 else ''} broken"
    elif problems:
        subject = f"Tracker reminder: {len(problems)} source{'s' if len(problems) != 1 else ''} still broken"
    else:
        subject = "Tracker: all sources working again"
    return subject, body


def payload_problems(body):
    """Checks on the exact HTML about to be sent (from the email-format standard)."""
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", body)).strip()
    out = []
    if body.count(TITLE) != 1:
        out.append(f"title appears {body.count(TITLE)} times")
    if GRADIENT not in body:
        out.append("header gradient missing")
    if "<table" not in body or not re.search(r"<tr[\s>]", body):
        out.append("no table")
    if len(plain) < 80:
        out.append(f"only {len(plain)} characters")
    if re.search(r"Matthew Tortoriello|It's just you against you", body):
        out.append("signature text in body")
    return out


def send(subject, body):
    """Send through Gmail SMTP; returns True when sent."""
    password = (os.environ.get("GMAIL_APP_PASSWORD") or "").replace(" ", "")
    if not password:
        log.warning("GMAIL_APP_PASSWORD not set; alert not sent: %s", subject)
        return False
    bad = payload_problems(body)
    if bad:
        log.error("Alert not sent (%s): %s", "; ".join(bad), subject)
        return False
    sender = os.environ.get("EMAIL_FROM") or "zennode@gmail.com"
    to = os.environ.get("EMAIL_TO") or "zennode@gmail.com"
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, sender, to
    msg.attach(MIMEText(html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", body)).strip()), "plain"))
    msg.attach(MIMEText(body, "html"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(sender, password)
        s.sendmail(sender, [to], msg.as_string())
    log.info("Sent alert: %s", subject)
    return True


def _notify(data, problems, new, fixed, now_dt, sender):
    """Decide whether to email, send, and record what you've been told."""
    last = data.get("last_email")
    due = bool(problems) and (not last or now_dt - datetime.fromisoformat(last) >= timedelta(hours=REMIND_HOURS))
    if not (new or due or fixed):
        return False
    subject, body = build(problems, new, fixed, data.get("sources", {}), os.environ.get("RUN_URL", ""))
    if not sender(subject, body):
        return False  # try again next run
    data["alerted"] = sorted(problems)
    data["last_email"] = now_dt.isoformat(timespec="minutes")
    return True


def check(health, path=STATE, now_dt=None, sender=send):
    """Called by the tracker after a run that finished. Never raises."""
    try:
        now_dt = now_dt or datetime.now(EASTERN)
        data = _load(path)
        run = data.setdefault("sources", {}).setdefault(RUN_SOURCE, {})
        run["failures"] = 0  # this run finished
        run.pop("since", None)
        problems, new, fixed = evaluate(health, data, now_dt.strftime("%Y-%m-%d %H:%M"))
        _notify(data, problems, new, fixed, now_dt, sender)
        _save(path, data)
        return problems
    except Exception:
        log.exception("source alert check failed")
        return {}


def run_failed(url, path=STATE, now_dt=None, sender=send):
    """Called by the workflow when tracker.py crashed or timed out."""
    now_dt = now_dt or datetime.now(EASTERN)
    if not os.path.exists(os.path.join(os.path.dirname(path), "state.json")):
        # Failed before the state was restored (checkout or install). Writing a file here
        # would get the near-empty folder saved over the real state, so just say so.
        problems = {RUN_SOURCE: ("The tracker run failed before it started (setup or install step) - "
                                 "the sheet is not being updated.", url)}
        subject, body = build(problems, [RUN_SOURCE], [], {}, url)
        sender(subject, body)
        return
    data = _load(path)
    sources = data.setdefault("sources", {})
    run = sources.setdefault(RUN_SOURCE, {})
    run["failures"] = run.get("failures", 0) + 1
    run["url"] = url
    if run["failures"] >= ERROR_RUNS:
        run.setdefault("since", now_dt.strftime("%Y-%m-%d %H:%M"))
        problems = {RUN_SOURCE: (f"The whole tracker run failed {run['failures']} times in a row - "
                                 "the sheet is not being updated.", url)}
        for name in data.get("alerted", []):  # what was already broken stays listed
            if name != RUN_SOURCE:
                problems[name] = ("Still broken as of the last run that finished.", "")
        new = [] if RUN_SOURCE in data.get("alerted", []) else [RUN_SOURCE]
        _notify(data, problems, new, [], now_dt, sender)
    _save(path, data)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-failed", metavar="RUN_URL", help="record that the tracker run failed")
    ap.add_argument("--state", default=STATE)
    args = ap.parse_args()
    if args.run_failed is None:
        sys.exit("Use --run-failed URL; source checks run from tracker.py")
    run_failed(args.run_failed, args.state)


if __name__ == "__main__":
    main()
