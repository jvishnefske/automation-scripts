#!/usr/bin/env python3
"""Monthly instructor payment calculator for the treasurer (run by hand).

python PayCalc.py                       # most recent full month
python PayCalc.py --start 2022-12-01 --end 2023-01-01
"""

import argparse
import csv
import logging
import os
import sys
import traceback
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from automationscript import connect_wild_apricot, mailer_from_config
from automationscript.config import load_config
from wildapricot_api import WaApiClient

log = logging.getLogger("paycalc")

INSTRUCTOR_PERCENTAGE = 0.75
REGULAR_FACILITY_FEE = 5
SAFETY_FACILITY_FEE = 20
SAFETY_HOURLY = 15
UNKNOWN_INSTRUCTOR = "-INSTRUCTOR UNKNOWN-"


def previous_month(today):
    """``(first day of last month, first day of this month)``."""
    first_this_month = today.replace(day=1)
    first_last_month = (first_this_month - timedelta(days=1)).replace(day=1)
    return first_last_month, first_this_month


def instructor_from_tags(tags):
    name = email = None
    for tag in tags or []:
        key, _sep, value = tag.partition(":")
        if key in ("instructor_name", "host_name"):
            name = value
        elif key in ("instructor_email", "host_email"):
            email = value
    return name, email


def is_safety_class(event_name):
    lowered = event_name.lower()
    return "safety class" in lowered or "woodshop authorization" in lowered


def event_payment(event_name, registrants, duration_hours):
    """Instructor payment for one event.

    Regular classes pay 75% of member fees plus 75% of (non-member fee - $5 facility fee).
    Safety classes pay $15 per (rounded, at least one) hour when anyone registered.
    """
    if is_safety_class(event_name):
        return max(round(duration_hours), 1) * SAFETY_HOURLY if registrants else 0
    instructor_fees = 0
    for registrant in registrants:
        kind = registrant["RegistrationType"]["Name"].lower()
        fee = int(registrant["RegistrationFee"])
        if kind == "makeict members":
            instructor_fees += fee
        elif kind == "non-members":
            instructor_fees += max(fee - REGULAR_FACILITY_FEE, 0)
        else:
            log.warning("Unhandled registration type %r in %s", kind, event_name)
    return instructor_fees * INSTRUCTOR_PERCENTAGE


def unpaid(registrants):
    return [r for r in registrants if r["RegistrationFee"] != r["PaidSum"]]


def write_payments_csv(handle, payment_summary):
    """One block per instructor (by e-mail, first-seen order) with a total row."""
    writer = csv.writer(handle)
    writer.writerow(["Name", "Email", "Date", "Title", "Amount"])
    emails = list(dict.fromkeys(p["instructor_email"] for p in payment_summary))
    for email in emails:
        rows = [p for p in payment_summary if p["instructor_email"] == email]
        name = rows[0]["instructor_name"] or UNKNOWN_INSTRUCTOR
        for p in rows:
            writer.writerow([name, email, p["event_date"], p["event_name"], p["payment"]])
        writer.writerow([name, email, "", "Total:", sum(p["payment"] for p in rows)])
        writer.writerow([""])


def calculate(api, start_date, end_date):
    payment_summary, unpaid_registrations = [], []
    for event in api.GetEventsByDate(start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d")) or []:
        registrants = api.GetRegistrantsByEventID(event["Id"]) or []
        unpaid_registrations.extend(unpaid(registrants))
        duration = (api.WADateToDateTime(event["EndDate"]) - api.WADateToDateTime(event["StartDate"])) / timedelta(
            hours=1
        )
        name, email = instructor_from_tags(event.get("Tags"))
        payment_summary.append(
            {
                "event_name": event["Name"],
                "event_date": event["StartDate"][5:10],
                "instructor_name": name,
                "instructor_email": email,
                "payment": event_payment(event["Name"], registrants, duration),
            }
        )
    return payment_summary, unpaid_registrations


def confined_path(requested, base=None):
    """Resolve ``requested`` inside ``base`` (default: the working directory); refuse a path that leaves it."""
    root = os.path.realpath(base or os.getcwd())
    path = os.path.realpath(os.path.join(root, requested))
    if path != root and not path.startswith(root + os.sep):
        raise ValueError(f"the output path must be inside {root}")
    return path


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=date.fromisoformat, help="first day (YYYY-MM-DD)")
    parser.add_argument("--end", type=date.fromisoformat, help="day after the last day (YYYY-MM-DD)")
    parser.add_argument("--output-dir", default="Instructor Payments",
                        help="directory for the CSV, inside the working directory")
    args = parser.parse_args(argv)
    try:
        args.output_dir = confined_path(args.output_dir)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main(argv=None, api_factory=WaApiClient):
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args(argv)
    config = load_config()
    today = datetime.now(ZoneInfo(config.get("script", "timezone", fallback="America/Chicago"))).date()
    start, end = previous_month(today)
    start = args.start or start
    end = args.end or end
    try:
        api = connect_wild_apricot(api_factory(), config.get("api", "key"))
        payment_summary, unpaid_registrations = calculate(api, start, end)
        os.makedirs(args.output_dir, exist_ok=True)
        path = confined_path(f"Instructor Payments {start:%B} {start.year}.csv", base=args.output_dir)
        with open(path, "w", newline="") as handle:
            write_payments_csv(handle, payment_summary)
        log.info("Wrote %s (%s - %s)", path, start, end)
        for r in unpaid_registrations:
            log.info(
                "Unpaid: %s / %s owes %s (attended: %s)",
                r["Event"]["Name"],
                r["Contact"]["Name"],
                r["RegistrationFee"] - r["PaidSum"],
                r["IsCheckedIn"],
            )
    except Exception:
        mailer_from_config(config).send(
            [config.get("email", "adminAddress")], "Payment Calculator Crash", traceback.format_exc()
        )
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
