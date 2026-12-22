#!/usr/bin/env python3
"""E-mail a survey link to everyone who checked in to a class during the past week."""

import logging
import os
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from automationscript import Script, connect_wild_apricot
from automationscript.config import state_path
from wildapricot_api import WaApiClient

log = logging.getLogger(__name__)

SURVEY_URL = (
    "https://docs.google.com/forms/d/e/1FAIpQLSew_pFQ26mvqMUUWUHFsVZHWikXuAsuupSNVmhJv3kvYxHbDw/"
    "viewform?entry.1220350320="
)
WA_DATE = "%Y-%m-%dT%H:%M:%S%z"


def survey_link(event_name):
    return SURVEY_URL + quote_plus(event_name)


def registration_info(registrant):
    info = {field["SystemCode"]: field["Value"] for field in registrant.get("RegistrationFields", [])}
    info["Id"] = registrant["Id"]
    return info


class ChildScript(Script):
    def Setup(self):
        self.mailer.setDisplayName("MakeICT Events")
        self.mailer.setFromAddress("events-monitor@makeict.org")
        self.WA_API = connect_wild_apricot(WaApiClient(), self.config.get("api", "key"))
        self.processed_filename = state_path(self.config, "followup_processed.txt")

    def WriteProcessedID(self, registration_id):
        with open(self.processed_filename, "a") as f:
            f.write(f"{int(registration_id)}\n")

    def ReadProcessedIDs(self):
        if not os.path.exists(self.processed_filename):
            return set()
        with open(self.processed_filename) as f:
            return {int(line) for line in (raw.strip() for raw in f) if line.isdigit()}

    def SendSurveys(self, now=None):
        now = now or datetime.now().astimezone()
        processed_ids = self.ReadProcessedIDs()
        start_date = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0)
        end_date = (now - timedelta(days=1)).replace(hour=23, minute=59, second=59)
        with open(self.config.get("files", "classSurveyRequest")) as handle:
            template = handle.read()
        sent = 0
        for event in self.WA_API.GetEventsByDate(start_date.strftime(WA_DATE), end_date.strftime(WA_DATE)) or []:
            link = survey_link(event["Name"])
            attended = self.WA_API.GetRegistrantsByEventID(event["Id"], checked_in=True) or []
            for reg in (registration_info(r) for r in attended):
                if not reg.get("Email"):
                    log.info("Registration %s has no e-mail address", reg["Id"])
                    continue
                if reg["Id"] in processed_ids:
                    continue
                replacements = {
                    "FirstName": reg.get("FirstName", ""),
                    "EventName": event["Name"].strip(),
                    "SurveyLink": link,
                }
                self.mailer.SendTemplate(reg["Email"], template, replacements, test=self.debug)
                self.WriteProcessedID(reg["Id"])
                processed_ids.add(reg["Id"])
                sent += 1
        log.info("Sent %d class surveys", sent)
        return sent

    def Run(self):
        self.SendSurveys()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ChildScript("Class Followup Sender").RunAndNotify()
