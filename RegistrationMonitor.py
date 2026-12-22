#!/usr/bin/env python3
"""Watch upcoming Wild Apricot events: chase unpaid registrations, request waivers and send
event reminders and instructor confirmations."""

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from automationscript import Script, connect_wild_apricot
from database import Database
from wildapricot_api import WaApiClient

log = logging.getLogger(__name__)

TIME_FORMAT = "%B %d, %Y at %I:%M%p"
REGISTRATION_URL = "https://api.wildapricot.org/v2.1/accounts/84576/EventRegistrations/%d"


def split_contact_name(name):
    """Wild Apricot shows contacts as ``"Last, First"``; return ``(first, last)``."""
    last, _sep, first = (name or "").partition(",")
    return first.strip(), last.strip()


def sub_field(record, field, subfield):
    for item in record.get(field) or []:
        if item.get("FieldName") == subfield:
            return item.get("Value")
    return None


def registration_email(registration):
    for field in registration.get("RegistrationFields") or []:
        if field.get("SystemCode") == "Email":
            return field.get("Value")
    return None


def event_tags(event):
    """Parse ``key:value`` event tags into a dict (later tags win)."""
    tags = {}
    for tag in event.get("Tags") or []:
        key, sep, value = tag.partition(":")
        if sep:
            tags[key] = value
    return tags


def has_checkin_volunteer(event):
    return "checkin" in event_tags(event)


def drop_date(registration_date, event_start, unpaid_cutoff, unpaid_buffer, noshow_drop):
    """When an unpaid registration will be dropped."""
    lead_time = event_start - registration_date
    if lead_time > unpaid_cutoff + unpaid_buffer:
        return event_start - unpaid_cutoff
    if lead_time > unpaid_buffer:
        return registration_date + unpaid_buffer
    return event_start - noshow_drop


class ChildScript(Script):
    def Setup(self):
        self.mailer.setDisplayName("MakeICT Events")
        self.mailer.setFromAddress("events-monitor@makeict.org")
        self.WA_API = connect_wild_apricot(WaApiClient(), self.config.get("api", "key"))

    def load_settings(self):
        thresholds = self.config["thresholds"]
        self.tzlocal = ZoneInfo(self.config.get("script", "timezone", fallback="America/Chicago"))
        self.unpaid_cutoff = timedelta(days=int(thresholds["unpaidCutOff"]))
        self.unpaid_buffer = timedelta(hours=int(thresholds["unpaidBuffer"]))
        self.noshow_drop = timedelta(minutes=int(thresholds["noShowDrop"]))
        self.nag_buffer = timedelta(minutes=int(thresholds["nagBuffer"]))
        self.enforcement_date = datetime.strptime(thresholds["enforcementDate"], "%m-%d-%y %z")
        self.reminders_days = [timedelta(days=int(day)) for day in thresholds["reminderDays"].split(",")]

    def now(self):
        return datetime.now(self.tzlocal)

    def template(self, option):
        with open(self.config.get("files", option)) as handle:
            return handle.read()

    def FilterClassesWithNoCheckinVolunteer(self, events):
        return [event for event in events or [] if not has_checkin_volunteer(event)]

    def needs_waiver(self, registrant):
        if sub_field(registrant, "RegistrationFields", "WaiverDate") or sub_field(
            registrant, "RegistrationFields", "WaiverLink"
        ):
            return False
        contact = self.WA_API.GetContactById(registrant["Contact"]["Id"]) or {}
        return not sub_field(contact, "FieldValues", "WaiverDate") and not sub_field(
            contact, "FieldValues", "WaiverLink"
        )

    def SendWaiverReminders(self, events):
        unwaivered = []
        for event in events:
            registrants = self.WA_API.GetRegistrantsByEventID(event["Id"])
            if registrants is False:
                return False
            unwaivered.extend(r for r in registrants if self.needs_waiver(r))

        template = self.template("waiverReminder")
        for ur in unwaivered:
            email = registration_email(ur)
            first, last = split_contact_name(ur["Contact"]["Name"])
            event_start = self.WA_API.WADateToDateTime(ur["Event"]["StartDate"])
            replacements = {
                "FirstName": first,
                "EventName": ur["Event"]["Name"].strip(),
                "EventDate": event_start.strftime(TIME_FORMAT),
                "UserID": ur["Contact"]["Id"],
            }
            subject = self.mailer.SendTemplate(email, template, replacements, self.debug)

            # Mark the registration so the registrant is not asked again.
            for field in ur["RegistrationFields"]:
                if field["FieldName"] == "WaiverDate":
                    field["Value"] = "WaiverRequested"
            self.WA_API._make_api_request(REGISTRATION_URL % ur["Id"], ur, method="PUT")
            self.db.AddLogEntry(
                ur["Event"]["Name"].strip(), f"{first} {last}", email, action=f"Send email with subject `{subject}`"
            )
        return True

    def unpaid_action(self, ur, new_registration, now):
        """Return ``(template option, delete?)`` for an unpaid registration, or None."""
        registration_date = self.WA_API.WADateToDateTime(ur["RegistrationDate"])
        event_start = self.WA_API.WADateToDateTime(ur["Event"]["StartDate"])
        since_registration = now - registration_date
        if self.WA_API.CheckPendingPayment(ur) or since_registration <= self.nag_buffer:
            return None
        if new_registration:
            before = registration_date < self.enforcement_date
            return ("pre-warningTemplate" if before else "warningTemplate"), False
        if (
            since_registration > self.unpaid_buffer
            and event_start - now < self.unpaid_cutoff
            and registration_date > self.enforcement_date
        ):
            return "cancellationTemplate", True
        return None

    def ProcessUnpaidRegistrants(self, events):
        unpaid = []
        for event in events:
            if event["PendingRegistrationsCount"] > 0:
                registrants = self.WA_API.GetRegistrantsByEventID(event["Id"])
                if registrants is False:
                    return False
                unpaid.extend(r for r in registrants if r["PaidSum"] != r["RegistrationFee"])

        now = self.now()
        for ur in unpaid:
            new_registration = not self.db.GetEntryByRegistrationID(ur["Id"])
            action = self.unpaid_action(ur, new_registration, now)
            if action is None:
                continue
            template_option, delete_registration = action
            email = registration_email(ur)
            first, last = split_contact_name(ur["Contact"]["Name"])
            event_name = ur["Event"]["Name"].strip()
            registration_date = self.WA_API.WADateToDateTime(ur["RegistrationDate"])
            event_start = self.WA_API.WADateToDateTime(ur["Event"]["StartDate"])
            replacements = {
                "FirstName": first,
                "EventName": event_name,
                "EventDate": event_start.strftime(TIME_FORMAT),
                "UnpaidDropDate": drop_date(
                    registration_date, event_start, self.unpaid_cutoff, self.unpaid_buffer, self.noshow_drop
                ).strftime(TIME_FORMAT),
                "EnforcementDate": self.enforcement_date.strftime("%B %d, %Y"),
                "CancellationWindow": self.unpaid_cutoff.days,
            }
            subject = self.mailer.SendTemplate(email, self.template(template_option), replacements, self.debug)

            if new_registration:
                self.db.AddEntry(first, last, email, ur["Contact"]["Id"], ur["Id"])
                self.db.AddLogEntry(
                    event_name, f"{first} {last}", email, action="Add unpaid registration to nag database."
                )
                self.db.SetFirstNagSent(ur["Id"])
            elif delete_registration:
                if not self.debug:
                    self.WA_API.DeleteRegistration(ur["Id"])
                self.db.AddLogEntry(event_name, ur["Contact"]["Name"], email, action="Delete registration")
                self.db.SetRegistrationDeleted(ur["Id"])
            self.db.AddLogEntry(event_name, f"{first} {last}", email, action=f"Send email with subject `{subject}`")
        return True

    def confirm_with_instructor(self, event, event_start):
        tags = event_tags(event)
        instructor_email = tags.get("instructor_email", "").strip()
        instructor_name = tags.get("instructor_name", "").strip()
        if not instructor_email:
            return
        replacements = {
            "FirstName": (instructor_name.split() or [""])[0],
            "EventName": event["Name"].strip(),
            "EventDate": event_start.strftime(TIME_FORMAT),
        }
        self.mailer.SendTemplate(instructor_email, self.template("classConfirmation"), replacements, self.debug)
        self.db.AddLogEntry(
            event["Name"].strip(), instructor_name, instructor_email, action="Send class confirmation email"
        )

    def reminder_due(self, event_id, index, time_before_class):
        """Reminder ``index`` (1-based) is due once inside its window and not yet sent."""
        days = self.reminders_days
        if time_before_class >= days[index - 1]:
            return False
        later_window = days[index] if index < len(days) else None
        if later_window is not None and time_before_class <= later_window:
            return False
        getters = {1: self.db.GetFirstEventNagSent, 2: self.db.GetSecondEventNagSent, 3: self.db.GetThirdEventNagSent}
        return index in getters and not getters[index](event_id)

    def mark_reminder_sent(self, event_id, index):
        setters = {1: self.db.SetFirstEventNagSent, 2: self.db.SetSecondEventNagSent, 3: self.db.SetThirdEventNagSent}
        setters[index](event_id)

    def send_reminder(self, event, event_start, index):
        registrants = self.WA_API.GetRegistrantsByEventID(event["Id"])
        if not registrants:
            log.warning("Failed to get registrant list for event %s", event["Id"])
            return
        template = self.template("eventReminder")
        for r in registrants:
            email = registration_email(r)
            first, last = split_contact_name(r["Contact"]["Name"])
            replacements = {
                "FirstName": first,
                "EventName": event["Name"].strip(),
                "EventDate": event_start.strftime(TIME_FORMAT),
                "ReminderNumber": index,
            }
            self.mailer.SendTemplate(email, template, replacements, self.debug)
            self.db.AddLogEntry(event["Name"].strip(), f"{first} {last}", email, action="Send event reminder email")

    def SendEventReminders(self, events):
        for event in events or []:
            event_start = self.WA_API.WADateToDateTime(event["StartDate"])
            time_before_class = event_start - self.now()
            if not self.db.GetEntryByEventID(event["Id"]):
                self.confirm_with_instructor(event, event_start)
                self.db.AddEventToDB(event["Id"])
                self.db.AddLogEntry(
                    event["Name"].strip(), None, None, action=f"Add event `{event['Name'].strip()}` to database"
                )
            for index in range(1, len(self.reminders_days) + 1):
                if self.reminder_due(event["Id"], index, time_before_class):
                    self.mark_reminder_sent(event["Id"], index)
                    self.send_reminder(event, event_start, index)

    def Run(self):
        self.load_settings()
        self.db = Database.from_config(self.config)
        upcoming_events = self.WA_API.GetUpcomingEvents()
        if upcoming_events is False:
            raise ConnectionError("Wild Apricot did not return the upcoming events")
        self.ProcessUnpaidRegistrants(upcoming_events)
        self.SendWaiverReminders(upcoming_events)
        self.SendEventReminders(upcoming_events)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ChildScript("New Registration Monitor").RunAndNotify()
