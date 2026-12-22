import json

import pytest

import smartwaiver_client as sw

SUMMARY = {"waiverId": "6jebdfxzvrdkd", "templateId": "t1", "title": "Waiver", "createdOn": "2024-05-01 10:00:00",
           "expirationDate": "", "expired": False, "verified": True, "kiosk": False, "firstName": "Jane",
           "middleName": "", "lastName": "Doe", "dob": "1990-01-02", "isMinor": False, "tags": ["WA_ID 7"]}


class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        if isinstance(self._body, str):
            return json.loads(self._body)
        return self._body


class FakeSession:
    def __init__(self, response):
        self.headers = {}
        self.response = response
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return self.response


def test_parse_summaries():
    summaries = sw.parse_summaries({"type": "waivers", "waivers": [SUMMARY]})
    assert summaries == [sw.WaiverSummary("6jebdfxzvrdkd", "2024-05-01 10:00:00", "Jane", "Doe", "1990-01-02",
                                          False, ("WA_ID 7",))]


def test_parse_summary_defaults_optional_fields():
    record = {"waiverId": "abc", "createdOn": "2024-05-01 10:00:00", "firstName": None, "dob": None}
    summary = sw.parse_summary(record)
    assert summary.first_name == ""
    assert summary.dob == ""
    assert summary.tags == ()
    assert summary.is_minor is False


@pytest.mark.parametrize("body", [None, [], "x", {"type": "waiver", "waivers": []}, {"type": "waivers"},
                                  {"type": "waivers", "waivers": {}}, {"type": "waivers", "waivers": [1]},
                                  {"type": "waivers", "waivers": [dict(SUMMARY, waiverId="../x")]},
                                  {"type": "waivers", "waivers": [dict(SUMMARY, waiverId=7)]},
                                  {"type": "waivers", "waivers": [dict(SUMMARY, createdOn=None)]},
                                  {"type": "waivers", "waivers": [dict(SUMMARY, tags="WA_ID 7")]},
                                  {"type": "waivers", "waivers": [dict(SUMMARY, tags=[7])]},
                                  {"type": "waivers", "waivers": [dict(SUMMARY, isMinor="no")]}])
def test_parse_summaries_rejects(body):
    with pytest.raises(sw.SmartwaiverError):
        sw.parse_summaries(body)


def test_parse_waiver():
    waiver = sw.parse_waiver({"type": "waiver", "waiver": {"waiverId": "abc", "email": "jane@example.org"}})
    assert waiver == sw.Waiver("abc", "jane@example.org")
    assert sw.parse_waiver({"type": "waiver", "waiver": {"waiverId": "abc"}}).email == ""
    for body in ({"type": "waiver", "waiver": []}, {"type": "waivers", "waiver": {}},
                 {"type": "waiver", "waiver": {"waiverId": "abc", "email": 5}}):
        with pytest.raises(sw.SmartwaiverError):
            sw.parse_waiver(body)


def test_client_lists_summaries_with_key_and_timeout():
    session = FakeSession(FakeResponse(200, {"type": "waivers", "waivers": [SUMMARY]}))
    client = sw.SmartwaiverClient("key-1", session=session, timeout=5)
    summaries = client.get_waiver_summaries(500, from_dts="2024-01-01T00:00:00", to_dts="2024-02-01T00:00:00")
    assert [s.waiver_id for s in summaries] == ["6jebdfxzvrdkd"]
    assert session.headers["sw-api-key"] == "key-1"
    assert session.calls == [(f"{sw.BASE_URL}/waivers",
                              {"limit": 100, "fromDts": "2024-01-01T00:00:00", "toDts": "2024-02-01T00:00:00"}, 5)]


def test_client_gets_waiver_without_pdf():
    session = FakeSession(FakeResponse(200, {"type": "waiver", "waiver": {"waiverId": "abc", "email": "j@x.org"}}))
    client = sw.SmartwaiverClient("key", session=session)
    assert client.get_waiver("abc").email == "j@x.org"
    assert session.calls == [(f"{sw.BASE_URL}/waivers/abc", {"pdf": "false"}, sw.DEFAULT_TIMEOUT)]


@pytest.mark.parametrize("waiver_id", ["", "../templates", "a/b", "a b", None, "x" * 65])
def test_client_refuses_odd_waiver_ids(waiver_id):
    session = FakeSession(FakeResponse(200, {}))
    client = sw.SmartwaiverClient("key", session=session)
    with pytest.raises(sw.SmartwaiverError):
        client.get_waiver(waiver_id)
    assert session.calls == []


def test_client_reports_api_errors():
    client = sw.SmartwaiverClient("key", session=FakeSession(FakeResponse(401, {"type": "error",
                                                                              "message": "bad key"})))
    with pytest.raises(sw.SmartwaiverError, match="401: bad key") as error:
        client.get_waiver_summaries(10)
    assert error.value.status_code == 401
    client = sw.SmartwaiverClient("key", session=FakeSession(FakeResponse(500, ["?"])))
    with pytest.raises(sw.SmartwaiverError, match="error 500$"):
        client.get_waiver_summaries(10)
    client = sw.SmartwaiverClient("key", session=FakeSession(FakeResponse(200, "<html>")))
    with pytest.raises(sw.SmartwaiverError, match="not JSON"):
        client.get_waiver_summaries(10)
