#!/usr/bin/env python3
"""Keep the Discourse ``MakeICT_Members`` group in step with active Wild Apricot members."""

import logging
import time

from pydiscourse import DiscourseClient
from pydiscourse.exceptions import DiscourseClientError

from automationscript import Script, connect_wild_apricot
from waiver_matching import contact_emails, normalize_email
from wildapricot_api import WaApiClient

log = logging.getLogger(__name__)

MEMBER_LEVELS = frozenset(
    {
        "Monthly",
        "6 Months",
        "12 Months",
        "Monthly (grandfathered)",
        "6 months (grandfathered)",
        "12 months (grandfathered)",
        "Scholarship (monthly)",
        "Scholarship (6 months)",
        "Scholarship (12 months)",
        "36 months",
        "60 months",
    }
)
GROUP_NAME = "MakeICT_Members"


def is_active_member(contact):
    level = contact.get("MembershipLevel") or {}
    return (
        level.get("Name") in MEMBER_LEVELS
        and contact.get("Status") == "Active"
        and bool(contact.get("MembershipEnabled"))
    )


def index_contacts_by_email(wa_contacts):
    """Map every normalised address to the contacts that carry it."""
    index = {}
    for contact in wa_contacts or []:
        for email in contact_emails(contact):
            index.setdefault(email, []).append(contact)
    return index


def contacts_for_user(index, emails):
    found = []
    for email in emails:
        for contact in index.get(normalize_email(email), []):
            if contact not in found:
                found.append(contact)
    return found


class ChildScript(Script):
    sleep = staticmethod(time.sleep)

    def Setup(self):
        self.WA_API = connect_wild_apricot(WaApiClient(), self.config.get("api", "key"))
        self.discourse_api = DiscourseClient(
            self.config.get("discourse_api", "site"),
            api_username=self.config.get("discourse_api", "username"),
            api_key=self.config.get("discourse_api", "key"),
        )
        self.member_group_id = self.discourse_api._get(f"/groups/{GROUP_NAME}.json")["group"]["id"]

    def SyncUser(self, d_user, wa_contacts):
        in_group = d_user.get("primary_group_id") == self.member_group_id
        if any(is_active_member(contact) for contact in wa_contacts):
            if in_group:
                return "kept"
            try:
                self.discourse_api.add_group_member(self.member_group_id, d_user["username"])
            except DiscourseClientError:
                log.warning("Failed to add %s to %s", d_user["username"], GROUP_NAME)
                return "failed"
            return "added"
        if in_group:
            self.discourse_api.delete_group_member(self.member_group_id, d_user["id"])
            return "removed"
        return "skipped"

    def SyncUsers(self, disc_users, wa_contacts):
        index = index_contacts_by_email(wa_contacts)
        for entry in disc_users:
            user = self.discourse_api.user_all(entry["user"]["id"])
            emails = self.discourse_api.user_emails(user["username"])
            addresses = [emails["email"], *emails.get("secondary_emails", [])]
            self.SyncUser(user, contacts_for_user(index, addresses))
            self.sleep(2)

    def SyncAllUsers(self):
        response = self.discourse_api._get("/directory_items.json?period=all&order=post_count")
        discourse_users = response["directory_items"]
        while response["meta"]["total_rows_directory_items"] > len(discourse_users):
            response = self.discourse_api._get(response["meta"]["load_more_directory_items"])
            if not response["directory_items"]:
                break
            discourse_users += response["directory_items"]
        self.SyncUsers(discourse_users, self.WA_API.GetAllContacts())

    def Run(self):
        self.SyncAllUsers()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ChildScript("Sync Discourse Groups").RunAndNotify()
