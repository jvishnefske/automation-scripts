#!/usr/bin/env python3
"""Send the "Upcoming Events At MakeICT" newsletter through a Mailgun template (run by hand)."""

import json
import logging
import sys

import requests

from automationscript import connect_wild_apricot
from automationscript.config import load_config
from wildapricot_api import WaApiClient

log = logging.getLogger("upcoming-events")
TIMEOUT = 30


def group_events(api, upcoming_events):
    """Public events grouped by day, in start order: ``[{"date": "Jan 05", "events": [...]}]``."""
    days = []
    for event in sorted(upcoming_events, key=lambda e: e["StartDate"]):
        if event["AccessLevel"] == "AdminOnly":
            continue
        start = api.WADateToDateTime(event["StartDate"])
        day = start.strftime("%b %d")
        if not days or days[-1]["date"] != day:
            days.append({"date": day, "events": []})
        days[-1]["events"].append(
            {
                "time": start.strftime("%I:%M %p"),
                "name": event["Name"],
                "link": f"https://makeict.wildapricot.org/event-{event['Id']}",
            }
        )
    return days


def main(api_factory=WaApiClient, post=requests.post):
    logging.basicConfig(level=logging.INFO)
    config = load_config()
    api = connect_wild_apricot(api_factory(), config.get("api", "key"))
    variables = json.dumps({"events": group_events(api, api.GetUpcomingEvents() or [])})
    response = post(
        f"https://api.mailgun.net/v3/{config.get('mailgun', 'site')}/messages",
        auth=("api", config.get("mailgun", "api_key")),
        data={
            "from": "MakeICT Events <events@makeict.org>",
            "to": config.get("mailgun", "to", fallback="test_mailing_list@mg.makeict.org"),
            "subject": "Upcoming Events At MakeICT",
            "template": "upcoming_events",
            "h:X-Mailgun-Variables": variables,
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    log.info("Mailgun accepted the newsletter: %s", response.status_code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
