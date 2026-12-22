#!/usr/bin/env python3
"""Copy waiver dates (and dates of birth) from Smartwaiver to Wild Apricot contacts."""

import logging
import time
from datetime import UTC, datetime, timedelta

import smartwaiver
from smartwaiver.exceptions import SmartwaiverHTTPException, SmartwaiverSDKException

from automationscript import Script, connect_wild_apricot
from waiver_matching import find_contact, parse_wa_id_tag, parse_waiver_datetime
from wildapricot_api import WaApiClient

log = logging.getLogger(__name__)

PAGE_SIZE = 100
LOOKBACK = timedelta(days=14)
RETRIES = 3


def saved_waiver_date(contact):
    """The WaiverDate already on the contact, as an aware datetime, or None."""
    for field in contact.get("FieldValues") or []:
        if field.get("FieldName") == "WaiverDate":
            value = field.get("Value")
            if isinstance(value, str) and value.strip():
                try:
                    return parse_waiver_datetime(value)
                except ValueError:
                    log.warning("Contact %s has an unreadable WaiverDate %r", contact.get("Id"), value)
            return None
    return None


class ChildScript(Script):
    sleep = staticmethod(time.sleep)

    def Setup(self):
        self.WA_API = connect_wild_apricot(WaApiClient(), self.config.get("api", "key"))
        self.smartwaiver = smartwaiver.Smartwaiver(self.config.get("smartwaiver", "api_key"))

    def SetWaiverDate(self, contact_id, date):
        self.WA_API.UpdateContactField(contact_id, "WaiverDate", date)

    def SetDOB(self, contact_id, date):
        self.WA_API.UpdateContactField(contact_id, "DOB", date)

    def fetch_waiver(self, waiver_id):
        for attempt in range(1, RETRIES + 2):
            try:
                return self.smartwaiver.get_waiver(waiver_id, True)
            except (SmartwaiverHTTPException, SmartwaiverSDKException):
                if attempt > RETRIES:
                    raise
                log.warning("Smartwaiver error fetching %s (attempt %d)", waiver_id, attempt)
                self.sleep(5)
        return None

    def lookup_contact(self, wa_id, waiver, summary):
        for attempt in range(1, RETRIES + 2):
            try:
                if wa_id:
                    return self.WA_API.GetContactById(wa_id) or None
                return find_contact(self.WA_API, waiver.email, summary.first_name, summary.last_name)
            except ConnectionError:
                if attempt > RETRIES:
                    raise
                log.warning("Wild Apricot lookup failed (attempt %d); retrying", attempt)
                self.sleep(60)
        return None

    def process_summary(self, summary):
        """Update one contact from one waiver summary; return the waiver's timestamp."""
        waiver_date = parse_waiver_datetime(summary.created_on)
        wa_id = parse_wa_id_tag(summary.tags)
        if not wa_id and summary.is_minor:
            log.info("Skipping untagged minor waiver %s", summary.waiver_id)
            return waiver_date

        waiver = self.fetch_waiver(summary.waiver_id)
        contact = self.lookup_contact(wa_id, waiver, summary)
        if not contact:
            log.info("No Wild Apricot contact for waiver %s", summary.waiver_id)
            return waiver_date

        saved = saved_waiver_date(contact)
        if saved is not None and saved >= waiver_date:
            return waiver_date

        self.SetWaiverDate(contact["Id"], summary.created_on)
        self.sleep(3)
        if summary.dob:
            self.SetDOB(contact["Id"], summary.dob)
        log.info("Updated waiver date for contact %s", contact["Id"])
        return waiver_date

    def Run(self):
        to_dt = datetime.now(UTC)
        from_dt = to_dt - LOOKBACK
        while True:
            summaries = self.smartwaiver.get_waiver_summaries(
                PAGE_SIZE, from_dts=from_dt.isoformat(), to_dts=to_dt.isoformat()
            )
            previous = from_dt
            for summary in summaries:
                from_dt = max(from_dt, self.process_summary(summary))
            # Fewer than a full page means there is nothing more to fetch; a full page that
            # does not move the window forward would repeat forever.
            if len(summaries) < PAGE_SIZE or from_dt <= previous:
                break


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ChildScript("Waiver Check").RunAndNotify()
