from types import SimpleNamespace

import pytest

import WaiverCheck


class FakeWa:
    def __init__(self, contacts):
        self.contacts = {c["Id"]: c for c in contacts}
        self.updates = []

    def ConnectAPI(self, key):
        return True

    def GetContactById(self, contact_id):
        return self.contacts.get(contact_id)

    def GetFilteredContacts(self, query):
        return list(self.contacts.values())

    def UpdateContactField(self, contact_id, field, value):
        self.updates.append((contact_id, field, value))


class FakeSmartwaiver:
    def __init__(self, summaries, fail_times=0):
        self.summaries = summaries
        self.fail_times = fail_times
        self.calls = 0

    def get_waiver_summaries(self, limit, from_dts=None, to_dts=None):
        self.calls += 1
        return self.summaries if self.calls == 1 else []

    def get_waiver(self, waiver_id):
        if self.fail_times:
            self.fail_times -= 1
            raise WaiverCheck.SmartwaiverError("Smartwaiver API error 500: busy", 500)
        return SimpleNamespace(email="Jane.Doe@EXAMPLE.com")


def summary(**overrides):
    values = {"waiver_id": "w1", "created_on": "2024-05-01 10:00:00", "tags": [], "is_minor": False,
              "first_name": "Jane", "last_name": "Doe", "dob": "1990-01-02"}
    values.update(overrides)
    return SimpleNamespace(**values)


def contact(waiver_date=""):
    return {"Id": 42, "Email": "jane.doe@example.com", "FirstName": "Jane", "LastName": "Doe",
            "FieldValues": [{"FieldName": "WaiverDate", "Value": waiver_date}]}


@pytest.fixture
def make_script(config, fake_mailer, monkeypatch):
    def factory(contacts, summaries, fail_times=0):
        wa = FakeWa(contacts)
        sw = FakeSmartwaiver(summaries, fail_times)
        monkeypatch.setattr(WaiverCheck, "WaApiClient", lambda: wa)
        monkeypatch.setattr(WaiverCheck, "SmartwaiverClient", lambda key: sw)
        script = WaiverCheck.ChildScript("Waiver Check", config=config)
        script.sleep = lambda _seconds: None
        return script, wa, sw
    return factory


def test_updates_contact_matched_by_email_with_other_case(make_script):
    script, wa, _sw = make_script([contact()], [summary()])
    script.Run()
    assert wa.updates == [(42, "WaiverDate", "2024-05-01 10:00:00"), (42, "DOB", "1990-01-02")]


def test_skips_when_saved_waiver_is_newer(make_script):
    script, wa, _sw = make_script([contact("2024-06-01 00:00:00")], [summary()])
    script.Run()
    assert wa.updates == []


def test_unreadable_saved_date_is_overwritten(make_script):
    script, wa, _sw = make_script([contact("garbage")], [summary()])
    script.Run()
    assert wa.updates[0][1] == "WaiverDate"


def test_tagged_waiver_uses_contact_id(make_script):
    other = dict(contact(), Id=7, Email="someone@else.org")
    script, wa, _sw = make_script([other], [summary(tags=["WA_ID 7"], is_minor=True)])
    script.Run()
    assert wa.updates[0][0] == 7


def test_untagged_minor_is_skipped(make_script):
    script, wa, _sw = make_script([contact()], [summary(is_minor=True)])
    script.Run()
    assert wa.updates == []


def test_no_contact_found(make_script):
    script, wa, _sw = make_script([], [summary()])
    script.Run()
    assert wa.updates == []


def test_smartwaiver_retries_then_gives_up(make_script):
    script, wa, _sw = make_script([contact()], [summary()], fail_times=2)
    script.Run()
    assert wa.updates
    script, _wa, _sw = make_script([contact()], [summary()], fail_times=10)
    with pytest.raises(WaiverCheck.SmartwaiverError):
        script.Run()


def test_full_page_that_does_not_advance_stops(make_script):
    pages = [summary(waiver_id=str(i), created_on="2000-01-01 00:00:00") for i in range(100)]
    script, _wa, sw = make_script([], pages)
    script.Run()
    assert sw.calls == 1


def test_process_summary_reports_whether_it_updated(make_script):
    script, wa, _sw = make_script([contact()], [])
    script.Setup()
    assert script.process_summary(summary()) is True
    assert script.process_summary(summary(is_minor=True)) is False
    wa.contacts[42]["FieldValues"][0]["Value"] = "2024-06-01 00:00:00"
    assert script.process_summary(summary()) is False


def test_smartwaiver_network_errors_are_retried(make_script):
    script, wa, sw = make_script([contact()], [summary()])
    real_get_waiver = sw.get_waiver
    failures = [WaiverCheck.requests.ConnectionError("reset")]

    def flaky(waiver_id):
        if failures:
            raise failures.pop()
        return real_get_waiver(waiver_id)

    sw.get_waiver = flaky
    script.Run()
    assert wa.updates
