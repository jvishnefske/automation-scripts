"""Match Smartwaiver submissions to Wild Apricot contacts.

Fixes "Waivers won't match if email capitalization is different": addresses are compared
in a normalised form (trimmed, case-folded), and when Wild Apricot's own ``eq`` filter does
not return the contact because the stored capitalisation differs, the contact is looked
up by name and matched on the normalised address instead.  All values that go into a Wild
Apricot ``$filter`` are quoted and URL-encoded, so text typed into a waiver cannot change
the query.
"""

import re
import unicodedata
from datetime import UTC, datetime
from urllib.parse import quote

MAX_EMAIL_LENGTH = 254
MAX_NAME_LENGTH = 100
WAIVER_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_WA_ID_TAG = re.compile(r"WA_ID[\s:=#]+(\d{1,10})", re.IGNORECASE)
# Characters that only appear in quoted local parts or address lists, never in the plain
# addresses people type into a waiver; accepting them would let "a@b.org," compare equal
# to itself but not to the same address read out of a comma separated contact field.
_SPECIALS = set(',;<>()[]\\":')


def normalize_email(value):
    """Return a canonical form of an e-mail address for comparison, or None if it is not one.

    Leading/trailing whitespace is dropped, Unicode is NFKC-normalised and the whole
    address is case-folded: Wild Apricot and Smartwaiver both treat addresses as
    case-insensitive, so ``Jane.Doe@Example.COM`` and ``jane.doe@example.com`` are the
    same person.
    """
    if not isinstance(value, str):
        return None
    # NFKC_Casefold-style: NFKC, case-fold, NFKC again, so the result is a fixed point.
    email = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", value).casefold()).strip()
    if not email or len(email) > MAX_EMAIL_LENGTH:
        return None
    local, sep, domain = email.rpartition("@")
    if not sep or not local or not domain or "@" in local:
        return None
    if any(ch.isspace() or not ch.isprintable() or ch in _SPECIALS for ch in email):
        return None
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return None
    return email


def emails_match(left, right):
    a, b = normalize_email(left), normalize_email(right)
    return a is not None and a == b


def wa_string_literal(value):
    """Quote ``value`` as a Wild Apricot filter string literal (``'`` doubled)."""
    return "'" + value.replace("'", "''") + "'"


def wa_filter(*clauses):
    """Join ``(field, value)`` equality clauses with AND and URL-encode the expression."""
    expression = " AND ".join(f"{wa_string_literal(field)} eq {wa_string_literal(value)}" for field, value in clauses)
    return quote(expression, safe="")


def email_filter(email):
    return wa_filter(("e-Mail", email))


def name_filter(first_name, last_name):
    return wa_filter(("First name", first_name), ("Last name", last_name))


def contact_emails(contact):
    """Normalised addresses recorded on a Wild Apricot contact."""
    found = set()
    candidates = [contact.get("Email")]
    for field in contact.get("FieldValues") or []:
        if isinstance(field, dict) and field.get("SystemCode") in ("Email", "AdditionalEmails"):
            candidates.append(field.get("Value"))
    for candidate in candidates:
        if isinstance(candidate, str):
            for part in candidate.split(","):
                normalised = normalize_email(part)
                if normalised:
                    found.add(normalised)
    return found


def _is_active_member(contact):
    return bool(contact.get("MembershipEnabled")) and contact.get("Status") in ("Active", "PendingRenewal")


def select_contact(candidates, email):
    """Return the contact whose address matches ``email`` (None if there is none).

    Duplicate Wild Apricot accounts with the same address resolve to the active member if
    exactly one is, otherwise to the first one Wild Apricot returned (the old behaviour).
    """
    wanted = normalize_email(email)
    if wanted is None:
        return None
    matches = {}
    for contact in candidates or []:
        if isinstance(contact, dict) and wanted in contact_emails(contact):
            matches.setdefault(contact.get("Id"), contact)
    if not matches:
        return None
    contacts = list(matches.values())
    active = [contact for contact in contacts if _is_active_member(contact)]
    return active[0] if len(active) == 1 else contacts[0]


def parse_wa_id_tag(tags):
    """Find the Wild Apricot contact id in waiver tags such as ``"WA_ID 12345"``."""
    for tag in tags or []:
        if isinstance(tag, str):
            match = _WA_ID_TAG.fullmatch(tag.strip())
            if match:
                return int(match.group(1))
    return None


def parse_waiver_datetime(value):
    """Smartwaiver timestamps are ``YYYY-MM-DD HH:MM:SS`` in UTC."""
    return datetime.strptime(value.strip(), WAIVER_DATE_FORMAT).replace(tzinfo=UTC)


def _usable_name(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= MAX_NAME_LENGTH


def find_contact(api, email, first_name=None, last_name=None):
    """Look up the Wild Apricot contact for a waiver.

    1. ask Wild Apricot for the address as typed and in normalised form;
    2. if that finds nothing (Wild Apricot holds it with other capitalisation), ask for
       contacts with the waiver's first and last name;
    and keep only the one contact whose normalised address matches.
    """
    wanted = normalize_email(email)
    if wanted is None:
        return None
    queries = [email_filter(address) for address in dict.fromkeys([email.strip(), wanted])]
    if _usable_name(first_name) and _usable_name(last_name):
        queries.append(name_filter(first_name.strip(), last_name.strip()))
    seen = []
    for query in queries:
        result = api.GetFilteredContacts(query)
        if result is False:
            raise ConnectionError("Wild Apricot contact search failed")
        seen.extend(result or [])
        contact = select_contact(seen, wanted)
        if contact is not None:
            return contact
    return None
