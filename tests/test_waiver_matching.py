from datetime import UTC, datetime
from urllib.parse import unquote

import pytest

from waiver_matching import (
    contact_emails,
    email_filter,
    emails_match,
    find_contact,
    name_filter,
    normalize_email,
    parse_wa_id_tag,
    parse_waiver_datetime,
    select_contact,
)


@pytest.mark.parametrize(("raw", "expected"), [
    ("Jane.Doe@Example.COM", "jane.doe@example.com"),
    ("  jane.doe@example.com\n", "jane.doe@example.com"),
    ("ＪＡＮＥ@example.com", "jane@example.com"),  # full-width letters (NFKC)
    ("STRASSE@EXAMPLE.DE", "strasse@example.de"),
])
def test_normalize_email(raw, expected):
    assert normalize_email(raw) == expected


@pytest.mark.parametrize("raw", [None, 3, "", "   ", "no-at-sign", "@example.com", "jane@", "a@b@c.com",
                                 "jane doe@example.com", "jane@exa mple.com", "jane@.example.com",
                                 "jane@example..com", "jane@example.com.", "x" * 250 + "@example.com",
                                 "jane\x00@example.com", "p@oa,", "a,b@example.com", "<jane@example.com>",
                                 "jane@example.com;x@y.org"])
def test_normalize_email_rejects(raw):
    assert normalize_email(raw) is None


def test_emails_match_ignores_case_issue_20():
    # Regression for "Waivers won't match if email capitalization is different".
    assert emails_match("Jane.Doe@Example.com", "jane.doe@EXAMPLE.COM ")
    assert not emails_match("jane@example.com", "jane2@example.com")
    assert not emails_match("", "")


def test_filters_are_quoted_and_encoded():
    expression = unquote(email_filter("o'brien@example.com"))
    assert expression == "'e-Mail' eq 'o''brien@example.com'"
    hostile = unquote(email_filter("x' OR 'Id' gt '0"))
    assert hostile == "'e-Mail' eq 'x'' OR ''Id'' gt ''0'"
    assert "&" not in email_filter("a&b=c@example.com")
    assert unquote(name_filter("Mary Ann", "O'Neil")) == "'First name' eq 'Mary Ann' AND 'Last name' eq 'O''Neil'"


def test_contact_emails_reads_all_fields():
    contact = {"Email": "Main@Example.com", "FieldValues": [
        {"SystemCode": "Email", "Value": "main@example.com"},
        {"SystemCode": "AdditionalEmails", "Value": "Other@Example.com, bad address"},
        {"SystemCode": "Phone", "Value": "x@y.com"},
    ]}
    assert contact_emails(contact) == {"main@example.com", "other@example.com"}


def test_select_contact_prefers_single_active_member_and_dedupes():
    lapsed = {"Id": 1, "Email": "J@example.com", "Status": "Lapsed"}
    active = {"Id": 2, "Email": "j@EXAMPLE.com", "Status": "Active", "MembershipEnabled": True}
    assert select_contact([lapsed, active, active], "j@example.com") is active
    assert select_contact([lapsed, {"Id": 3, "Email": "j@example.com"}], "j@example.com") is lapsed
    assert select_contact([lapsed], "other@example.com") is None
    assert select_contact([lapsed], "not an email") is None
    assert select_contact(None, "j@example.com") is None


class FakeApi:
    """Wild Apricot stand-in whose ``eq`` filter is case-sensitive, like the real one appears to be."""

    def __init__(self, contacts, fail=False):
        self.contacts = contacts
        self.queries = []
        self.fail = fail

    def GetFilteredContacts(self, query):
        self.queries.append(unquote(query))
        if self.fail:
            return False
        expression = unquote(query)
        if expression.startswith("'e-Mail' eq "):
            value = expression[len("'e-Mail' eq '"):-1].replace("''", "'")
            return [c for c in self.contacts if c["Email"] == value]
        first = expression.split("'First name' eq '")[1].split("' AND")[0]
        return [c for c in self.contacts if c["FirstName"] == first]


def test_find_contact_falls_back_to_name_when_case_differs():
    stored = {"Id": 7, "Email": "Jane.Doe@Example.com", "FirstName": "Jane", "LastName": "Doe"}
    api = FakeApi([stored, {"Id": 8, "Email": "jane@other.org", "FirstName": "Jane", "LastName": "X"}])
    assert find_contact(api, "jane.doe@example.com", "Jane", "Doe") is stored
    assert len(api.queries) == 2  # the typed and the normalised address are identical here


def test_find_contact_exact_hit_needs_one_query():
    stored = {"Id": 7, "Email": "jane@example.com", "FirstName": "Jane", "LastName": "Doe"}
    api = FakeApi([stored])
    assert find_contact(api, "Jane@Example.com", "Jane", "Doe") is stored
    assert api.queries[0] == "'e-Mail' eq 'Jane@Example.com'"


def test_find_contact_without_names_or_match():
    api = FakeApi([{"Id": 7, "Email": "Jane@Example.com", "FirstName": "Jane", "LastName": "Doe"}])
    assert find_contact(api, "jane@example.com") is None
    assert find_contact(api, "not-an-email") is None
    assert find_contact(api, "jane@example.com", "J" * 500, "Doe") is None


def test_find_contact_reports_api_failure():
    api = FakeApi([], fail=True)
    with pytest.raises(ConnectionError):
        find_contact(api, "jane@example.com")


@pytest.mark.parametrize(("tags", "expected"), [
    (["WA_ID 12345"], 12345), (["foo", "wa_id: 99"], 99), (["WA_ID#7"], 7),
    (["WA_ID"], None), (["WA_ID abc"], None), (["WA_ID 123456789012"], None), ([None, 5], None), (None, None),
])
def test_parse_wa_id_tag(tags, expected):
    assert parse_wa_id_tag(tags) == expected


def test_parse_waiver_datetime_is_utc():
    assert parse_waiver_datetime("2024-03-01 12:30:00") == datetime(2024, 3, 1, 12, 30, tzinfo=UTC)
    with pytest.raises(ValueError):
        parse_waiver_datetime("yesterday")
