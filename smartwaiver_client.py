"""Minimal client for the Smartwaiver v4 REST API (the two calls WaiverCheck needs).

Replaces the ``smartwaiver-sdk`` package, which is published only as a source archive whose
``setup.py`` imports ``distutils`` (gone in Python 3.12) and whose requests carry no timeout.
Responses are parsed by the pure functions below so they can be tested and fuzzed directly.
"""
import re
from dataclasses import dataclass
from urllib.parse import quote

import requests

BASE_URL = "https://api.smartwaiver.com/v4"
DEFAULT_TIMEOUT = 30
MAX_PAGE_SIZE = 100
WAIVER_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")


class SmartwaiverError(Exception):
    """The API answered with an error, or with something that is not a valid response."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class WaiverSummary:
    waiver_id: str
    created_on: str
    first_name: str
    last_name: str
    dob: str
    is_minor: bool
    tags: tuple


@dataclass(frozen=True)
class Waiver:
    waiver_id: str
    email: str


def _text(record, key, required=True):
    value = record.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise SmartwaiverError(f"field {key!r} is missing or not text")
    return value


def _waiver_id(record):
    waiver_id = _text(record, "waiverId")
    if not WAIVER_ID_PATTERN.fullmatch(waiver_id):
        raise SmartwaiverError("waiverId has an unexpected format")
    return waiver_id


def _payload(body, kind):
    """Return the ``kind`` member of a v4 response body after checking its envelope."""
    if not isinstance(body, dict):
        raise SmartwaiverError("response is not a JSON object")
    if body.get("type") != kind or kind not in body:
        raise SmartwaiverError(f"response is not of type {kind!r}")
    return body[kind]


def parse_summary(record):
    if not isinstance(record, dict):
        raise SmartwaiverError("waiver summary is not an object")
    tags = record.get("tags") or []
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise SmartwaiverError("tags must be a list of text")
    is_minor = record.get("isMinor", False)
    if not isinstance(is_minor, bool):
        raise SmartwaiverError("isMinor must be true or false")
    return WaiverSummary(
        waiver_id=_waiver_id(record),
        created_on=_text(record, "createdOn"),
        first_name=_text(record, "firstName", required=False),
        last_name=_text(record, "lastName", required=False),
        dob=_text(record, "dob", required=False),
        is_minor=is_minor,
        tags=tuple(tags),
    )


def parse_summaries(body):
    """Waiver summaries of a ``GET /v4/waivers`` response body."""
    records = _payload(body, "waivers")
    if not isinstance(records, list):
        raise SmartwaiverError("waivers must be a list")
    return [parse_summary(record) for record in records]


def parse_waiver(body):
    """The waiver of a ``GET /v4/waivers/{id}`` response body."""
    record = _payload(body, "waiver")
    if not isinstance(record, dict):
        raise SmartwaiverError("waiver must be an object")
    return Waiver(waiver_id=_waiver_id(record), email=_text(record, "email", required=False))


def error_message(body, status_code):
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        return f"Smartwaiver API error {status_code}: {body['message']}"
    return f"Smartwaiver API error {status_code}"


class SmartwaiverClient:
    def __init__(self, api_key, session=None, timeout=DEFAULT_TIMEOUT):
        self._session = session or requests.Session()
        self._session.headers.update({"sw-api-key": api_key, "Accept": "application/json"})
        self._timeout = timeout

    def _get(self, path, params):
        response = self._session.get(f"{BASE_URL}{path}", params=params, timeout=self._timeout)
        try:
            body = response.json()
        except ValueError as exc:
            raise SmartwaiverError("response is not JSON", response.status_code) from exc
        if response.status_code != 200:
            raise SmartwaiverError(error_message(body, response.status_code), response.status_code)
        return body

    def get_waiver_summaries(self, limit, from_dts=None, to_dts=None):
        params = {"limit": max(1, min(int(limit), MAX_PAGE_SIZE))}
        if from_dts:
            params["fromDts"] = from_dts
        if to_dts:
            params["toDts"] = to_dts
        return parse_summaries(self._get("/waivers", params))

    def get_waiver(self, waiver_id):
        if not isinstance(waiver_id, str) or not WAIVER_ID_PATTERN.fullmatch(waiver_id):
            raise SmartwaiverError("waiver id has an unexpected format")
        return parse_waiver(self._get(f"/waivers/{quote(waiver_id, safe='')}", {"pdf": "false"}))
