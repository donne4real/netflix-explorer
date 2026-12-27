"""Unit tests for the leaving-soon email alert (no network, no real email)."""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

import alerts
from api_client import ApiError, NotFoundError

NOW = 1_800_000_000
DAY = 86400


def _show(title, **option):
    return {"title": title, "streamingOptions": {"us": [
        {"service": {"id": "netflix"}, "link": "https://nf/1", **option}]}}


def _client(shows: dict):
    def get_show(show_id, country=None):
        if isinstance(shows[show_id], Exception):
            raise shows[show_id]
        return shows[show_id]
    return MagicMock(get_show=MagicMock(side_effect=get_show))


def test_find_leaving_keeps_only_titles_inside_the_window():
    shows = {
        "soon": _show("Soon", expiresSoon=True, expiresOn=NOW + 3 * DAY),
        "later": _show("Later", expiresSoon=True, expiresOn=NOW + 20 * DAY),
        "undated": _show("Undated", expiresSoon=True),
        "staying": _show("Staying", expiresSoon=False),
        "gone": NotFoundError("404"),
        "error": ApiError("quota"),
    }
    items = [{"id": k, "title": k.title()} for k in shows]
    leaving, unchecked = alerts.find_leaving(_client(shows), items, "us", days=8, now=NOW)
    assert [t["title"] for t in leaving] == ["Soon", "Undated"]
    assert unchecked == ["Error"]


ENV = {
    "MOTN_API_KEY": "k", "WATCHLIST_JSON": json.dumps([{"id": "a", "title": "A"}]),
    "SMTP_HOST": "smtp.test", "SMTP_USER": "me@test", "SMTP_PASSWORD": "pw", "ALERT_TO": "you@test",
}


def _run(env, leaving, unchecked=()):
    with patch("alerts.find_leaving", return_value=(leaving, list(unchecked))), \
         patch("alerts.smtplib.SMTP") as smtp:
        code = alerts.main(env)
    return code, smtp.return_value.__enter__.return_value.send_message


def test_email_lists_leaving_titles(capsys):
    leaving = [{"title": "Dark", "when": "Leaving Dec 30, 2026", "link": "https://nf/1"}]
    code, send = _run(ENV, leaving)
    assert code == 0
    message = send.call_args.args[0]
    assert message["To"] == "you@test"
    assert "Dark" in message.get_content() and "Dec 30" in message.get_content()
    out = capsys.readouterr().out  # GitHub Actions logs are public on a public repo
    assert "Dark" not in out and "you@test" not in out


def test_no_email_when_nothing_is_leaving():
    code, send = _run(ENV, [])
    assert code == 0 and not send.called


def test_run_fails_visibly_when_nothing_could_be_checked():
    code, send = _run(ENV, [], unchecked=["A"])
    assert code == 1 and not send.called


@pytest.mark.parametrize("missing", ["MOTN_API_KEY", "WATCHLIST_JSON", "SMTP_HOST", "ALERT_TO"])
def test_unconfigured_alert_is_skipped(missing, capsys):
    code, send = _run({k: v for k, v in ENV.items() if k != missing}, [])
    assert code == 0 and not send.called
    assert missing in capsys.readouterr().out
