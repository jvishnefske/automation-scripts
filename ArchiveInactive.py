#!/usr/bin/env python3
"""Archive Wild Apricot contacts that are not members and have been inactive for 18 months."""

import logging
from datetime import UTC, datetime, timedelta

from automationscript import Script, connect_wild_apricot
from wildapricot_api import WaApiClient

log = logging.getLogger(__name__)

INACTIVE_FOR = timedelta(days=540)


def inactive_filter(cutoff_date):
    return f"'Archived'+eq+'False'+and+'Profile+last+updated'+le+{cutoff_date}+and+'Last+login+date'+le+{cutoff_date}"


def should_archive(contact):
    level = contact.get("MembershipLevel")
    return not level or level.get("Name") == "Non-Member"


class ChildScript(Script):
    def Setup(self):
        self.WA_API = connect_wild_apricot(WaApiClient(), self.config.get("api", "key"))

    def Run(self):
        cutoff = self.WA_API.DateTimeToWADate(datetime.now(UTC) - INACTIVE_FOR)
        inactive_contacts = self.WA_API.GetFilteredContacts(inactive_filter(cutoff))
        if inactive_contacts is False:
            raise ConnectionError("Wild Apricot contact search failed")
        archived = []
        for contact_id in [contact["Id"] for contact in inactive_contacts]:
            contact = self.WA_API.GetContactById(contact_id)
            if not contact:
                log.warning("Could not load contact %s", contact_id)
                continue
            if should_archive(contact):
                self.WA_API.UpdateContactField(int(contact_id), "Archived", True)
                archived.append(contact_id)
        log.info("Archived %d of %d inactive contacts", len(archived), len(inactive_contacts))
        return archived


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ChildScript("Archive Inactive WA Contacts").RunAndNotify()
