from datetime import datetime, timedelta, timezone

import pytest

import RegistrationMonitor as rm
from tests.conftest import FakeState

CENTRAL = timezone(timedelta(hours=-6))


def wa_date(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S%z")


class FakeWa:
    def __init__(self, events, registrants, contacts=None):
        self.events = events
        self.registrants = registrants
        self.contacts = contacts or {}
        self.puts = []
        self.deleted = []

    def ConnectAPI(self, key):
        return True

    def GetUpcomingEvents(self):
        return self.events

    def GetRegistrantsByEventID(self, event_id):
        return self.registrants.get(event_id, [])

    def GetContactById(self, contact_id):
        return self.contacts.get(contact_id, {"FieldValues": []})

    def WADateToDateTime(self, value):
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")

    def CheckPendingPayment(self, registration):
        return registration.get("pending", False)

    def DeleteRegistration(self, registration_id):
        self.deleted.append(registration_id)

    def _make_api_request(self, url, data, method=None):
        self.puts.append((url, method))


def test_helpers():
    assert rm.split_contact_name("Doe, Jane") == ("Jane", "Doe")
    assert rm.split_contact_name("Prince") == ("", "Prince")
    assert rm.split_contact_name(None) == ("", "")
    event = {"Tags": ["instructor_name:Ada Lovelace", "instructor_email:ada@example.org", "nocolon", "checkin:bob"]}
    assert rm.event_tags(event)["instructor_name"] == "Ada Lovelace"
    assert rm.has_checkin_volunteer(event)
    assert not rm.has_checkin_volunteer({"Tags": None})
    assert rm.sub_field({"F": [{"FieldName": "A", "Value": 1}]}, "F", "B") is None
    start = datetime(2024, 1, 10, tzinfo=CENTRAL)
    day, hour, minute = timedelta(days=1), timedelta(hours=1), timedelta(minutes=1)
    assert rm.drop_date(start - 20 * day, start, 7 * day, 24 * hour, minute) == start - 7 * day
    assert rm.drop_date(start - 3 * day, start, 7 * day, 24 * hour, minute) == start - 2 * day
    assert rm.drop_date(start - hour, start, 7 * day, 24 * hour, minute) == start - minute


@pytest.fixture
def make_script(config, fake_mailer, monkeypatch):
    def factory(wa, state):
        monkeypatch.setattr(rm, "WaApiClient", lambda: wa)
        monkeypatch.setattr(rm, "StateStore", lambda: state)
        return rm.ChildScript("Registration Monitor", config=config)
    return factory


def registration(reg_id, event, registered, name="Doe, Jane", paid=0, fee=20, fields=()):
    return {"Id": reg_id, "Contact": {"Id": 100 + reg_id, "Name": name}, "PaidSum": paid, "RegistrationFee": fee,
            "RegistrationDate": wa_date(registered), "Event": {"Name": event["Name"], "StartDate": event["StartDate"]},
            "RegistrationFields": [{"SystemCode": "Email", "FieldName": "Email", "Value": "jane@example.org"},
                                   {"SystemCode": "", "FieldName": "WaiverDate", "Value": ""}, *fields]}


def test_new_unpaid_registration_gets_warning(make_script, fake_mailer):
    now = datetime.now(CENTRAL)
    event = {"Id": 1, "Name": " Laser 101 ", "StartDate": wa_date(now + timedelta(days=20)),
             "PendingRegistrationsCount": 1, "Tags": []}
    reg = registration(5, event, now - timedelta(hours=2))
    wa, state = FakeWa([event], {1: [reg]}), FakeState({"event-1": []})
    make_script(wa, state).Run()
    subjects = [sent[1] for sent in fake_mailer.sent]
    assert "warningTemplate for Jane" in subjects
    assert state["registration-5"] == {"first_name": "Jane", "last_name": "Doe", "email": "jane@example.org",
                                       "user_id": 105}
    actions = [entry[3] for entry in state.log]
    assert actions[:2] == ["Add unpaid registration to nag database.",
                           "Send email with subject `warningTemplate for Jane`"]
    # waiver reminder also went out and the registration was marked
    assert "waiverReminder for Jane" in subjects
    assert wa.puts == [(rm.REGISTRATION_URL % 5, "PUT")]


def test_known_unpaid_registration_is_cancelled_near_class(make_script, fake_mailer):
    now = datetime.now(CENTRAL)
    event = {"Id": 1, "Name": "Laser", "StartDate": wa_date(now + timedelta(days=2)),
             "PendingRegistrationsCount": 1, "Tags": []}
    reg = registration(6, event, now - timedelta(days=3),
                       fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "on file"}])
    wa, state = FakeWa([event], {1: [reg]}), FakeState({"registration-6": {"email": "j"}, "event-1": []})
    make_script(wa, state).Run()
    assert wa.deleted == [6]
    assert state["registration-6"] == {"email": "j", "deleted": True}
    assert fake_mailer.sent[0][1] == "cancellationTemplate for Jane"


def test_debug_mode_does_not_delete(make_script, config):
    config.set("script", "debug", "true")
    now = datetime.now(CENTRAL)
    event = {"Id": 1, "Name": "Laser", "StartDate": wa_date(now + timedelta(days=2)),
             "PendingRegistrationsCount": 1, "Tags": []}
    reg = registration(6, event, now - timedelta(days=3),
                       fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "on file"}])
    wa = FakeWa([event], {1: [reg]})
    make_script(wa, FakeState({"registration-6": {}, "event-1": []})).Run()
    assert wa.deleted == []


def test_paid_or_pending_registrations_are_left_alone(make_script, fake_mailer):
    now = datetime.now(CENTRAL)
    event = {"Id": 1, "Name": "Laser", "StartDate": wa_date(now + timedelta(days=20)),
             "PendingRegistrationsCount": 1, "Tags": []}
    paid = registration(1, event, now - timedelta(hours=2), paid=20,
                        fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "x"}])
    pending = dict(registration(2, event, now - timedelta(hours=2),
                                fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "x"}]), pending=True)
    make_script(FakeWa([event], {1: [paid, pending]}), FakeState({"event-1": []})).Run()
    assert fake_mailer.sent == []


def test_new_event_confirms_instructor_and_reminders_follow_windows(make_script, fake_mailer):
    now = datetime.now(CENTRAL)
    event = {"Id": 9, "Name": "CNC", "StartDate": wa_date(now + timedelta(days=2, hours=1)),
             "PendingRegistrationsCount": 0,
             "Tags": ["instructor_name:Ada Lovelace", "instructor_email:ada@example.org"]}
    reg = registration(3, event, now - timedelta(days=5), paid=20,
                       fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "x"}])
    state = FakeState()
    script = make_script(FakeWa([event], {9: [reg]}), state)
    script.Run()
    subjects = [sent[1] for sent in fake_mailer.sent]
    assert subjects[0] == "classConfirmation for Ada"
    # 2 days out: inside the 3-day window, not yet inside the 1-day window -> reminder 2 only
    assert subjects.count("eventReminder for Jane") == 1
    assert state["event-9"] == [2]
    fake_mailer.sent.clear()
    script.Run()
    assert fake_mailer.sent == []


def test_upcoming_events_failure_raises(make_script):
    script = make_script(FakeWa(False, {}), FakeState())
    with pytest.raises(ConnectionError):
        script.Run()


def test_registrant_lookup_failure(make_script):
    wa = FakeWa([], {})
    script = make_script(wa, FakeState())
    script.load_settings()
    script.state = FakeState()
    wa.registrants = {1: False}
    events = [{"Id": 1, "Name": "x", "StartDate": wa_date(datetime.now(CENTRAL)), "PendingRegistrationsCount": 1}]
    assert script.ProcessUnpaidRegistrants(events) is False
    assert script.SendWaiverReminders(events) is False
    assert script.FilterClassesWithNoCheckinVolunteer([{"Tags": ["checkin:x"]}, {"Tags": []}]) == [{"Tags": []}]
