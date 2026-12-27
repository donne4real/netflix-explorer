"""Email the watchlist titles that leave Netflix soon.

Run weekly by .github/workflows/leaving-soon.yml, or by hand: `python alerts.py`.
Everything is configured through environment variables; see "Leaving-soon emails" in the README.
Output deliberately omits titles and addresses: Actions logs are public on a public repo.
"""
from __future__ import annotations

import json
import os
import smtplib
import sys
import time
from collections.abc import Mapping
from email.message import EmailMessage

from api_client import (
    ApiError, NotFoundError, StreamingAvailabilityClient, expiry_label, netflix_option_for_country,
)

REQUIRED = ("MOTN_API_KEY", "WATCHLIST_JSON", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "ALERT_TO")


def find_leaving(client, items: list[dict], country: str, days: int,
                 now: float | None = None) -> tuple[list[dict], list[str]]:
    """Return (titles leaving within `days`, titles that couldn't be checked).
    Titles leaving on an unannounced date are always included."""
    now = time.time() if now is None else now
    leaving, unchecked = [], []
    for item in items:
        try:
            show = client.get_show(item["id"], country)
        except NotFoundError:
            continue
        except ApiError:
            unchecked.append(item.get("title", "?"))
            continue
        opt = netflix_option_for_country(show, country)
        if not opt or not opt.get("expiresSoon"):
            continue
        expires = opt.get("expiresOn")
        if expires and not now <= expires <= now + days * 86400:
            continue
        leaving.append({"title": show.get("title", "?"), "when": expiry_label(opt), "link": opt.get("link") or ""})
    return leaving, unchecked


def build_email(leaving: list[dict], unchecked: list[str], sender: str, to: str) -> EmailMessage:
    lines = ["These titles on your watchlist are leaving Netflix:", ""]
    lines += [f"- {t['title']}: {t['when']}  {t['link']}".rstrip() for t in leaving]
    if unchecked:
        lines += ["", "Couldn't be checked this time: " + ", ".join(unchecked)]
    msg = EmailMessage()
    msg["Subject"] = f"{len(leaving)} watchlist title(s) leaving Netflix soon"
    msg["From"], msg["To"] = sender, to
    msg.set_content("\n".join(lines))
    return msg


def main(env: Mapping[str, str]) -> int:
    missing = [name for name in REQUIRED if not env.get(name)]
    if missing:
        print("Leaving-soon emails are not set up. Missing: " + ", ".join(missing))
        return 0
    client = StreamingAvailabilityClient(
        env["MOTN_API_KEY"], env.get("MOTN_USE_RAPIDAPI", "").lower() in ("1", "true", "yes"))
    items = [i for i in json.loads(env["WATCHLIST_JSON"]) if i.get("id")]
    leaving, unchecked = find_leaving(
        client, items, (env.get("ALERT_COUNTRY") or "us").lower(), int(env.get("ALERT_DAYS") or 8))
    print(f"Checked {len(items) - len(unchecked)} of {len(items)} titles; {len(leaving)} leaving soon.")
    if leaving:
        message = build_email(leaving, unchecked, env["SMTP_USER"], env["ALERT_TO"])
        with smtplib.SMTP(env["SMTP_HOST"], int(env.get("SMTP_PORT") or 587), timeout=30) as smtp:
            smtp.starttls()
            smtp.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
            smtp.send_message(message)
        print("Email sent.")
    # Fail the run (GitHub then notifies the owner) rather than silently miss a week
    return 1 if unchecked and not leaving else 0


if __name__ == "__main__":
    sys.exit(main(os.environ))
