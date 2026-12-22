from datetime import datetime, timedelta, timezone

import pytest

import RegistrationMonitor as rm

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


class FakeDb:
    def __init__(self, known_registrations=(), known_events=(), sent=()):
        self.known_registrations = set(known_registrations)
        self.known_events = set(known_events)
        self.sent = set(sent)
        self.log = []

    def GetEntryByRegistrationID(self, reg_id):
        return [reg_id] if reg_id in self.known_registrations else []

    def GetEntryByEventID(self, event_id):
        return [event_id] if event_id in self.known_events else []

    def AddEventToDB(self, event_id):
        self.known_events.add(event_id)

    def __getattr__(self, name):
        if name.startswith(("Get", "Set", "Add")) and "EventNagSent" in name:
            index = {"First": 1, "Second": 2, "Third": 3}[name[3:].split("Event")[0]]
            if name.startswith("Get"):
                return lambda event_id: (event_id, index) in self.sent
            return lambda event_id: self.sent.add((event_id, index))

        def record(*args, **kwargs):
            self.log.append((name, args, kwargs))
        return record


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
    def factory(wa, db):
        monkeypatch.setattr(rm, "WaApiClient", lambda: wa)
        monkeypatch.setattr(rm.Database, "from_config", classmethod(lambda cls, cfg: db))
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
    wa, db = FakeWa([event], {1: [reg]}), FakeDb(known_events={1})
    make_script(wa, db).Run()
    subjects = [sent[1] for sent in fake_mailer.sent]
    assert "warningTemplate for Jane" in subjects
    assert ("AddEntry", ("Jane", "Doe", "jane@example.org", 105, 5), {}) in db.log
    # waiver reminder also went out and the registration was marked
    assert "waiverReminder for Jane" in subjects
    assert wa.puts == [(rm.REGISTRATION_URL % 5, "PUT")]


def test_known_unpaid_registration_is_cancelled_near_class(make_script, fake_mailer):
    now = datetime.now(CENTRAL)
    event = {"Id": 1, "Name": "Laser", "StartDate": wa_date(now + timedelta(days=2)),
             "PendingRegistrationsCount": 1, "Tags": []}
    reg = registration(6, event, now - timedelta(days=3),
                       fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "on file"}])
    wa, db = FakeWa([event], {1: [reg]}), FakeDb(known_registrations={6}, known_events={1})
    make_script(wa, db).Run()
    assert wa.deleted == [6]
    assert fake_mailer.sent[0][1] == "cancellationTemplate for Jane"


def test_debug_mode_does_not_delete(make_script, config):
    config.set("script", "debug", "true")
    now = datetime.now(CENTRAL)
    event = {"Id": 1, "Name": "Laser", "StartDate": wa_date(now + timedelta(days=2)),
             "PendingRegistrationsCount": 1, "Tags": []}
    reg = registration(6, event, now - timedelta(days=3),
                       fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "on file"}])
    wa = FakeWa([event], {1: [reg]})
    make_script(wa, FakeDb(known_registrations={6}, known_events={1})).Run()
    assert wa.deleted == []


def test_paid_or_pending_registrations_are_left_alone(make_script, fake_mailer):
    now = datetime.now(CENTRAL)
    event = {"Id": 1, "Name": "Laser", "StartDate": wa_date(now + timedelta(days=20)),
             "PendingRegistrationsCount": 1, "Tags": []}
    paid = registration(1, event, now - timedelta(hours=2), paid=20,
                        fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "x"}])
    pending = dict(registration(2, event, now - timedelta(hours=2),
                                fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "x"}]), pending=True)
    make_script(FakeWa([event], {1: [paid, pending]}), FakeDb(known_events={1})).Run()
    assert fake_mailer.sent == []


def test_new_event_confirms_instructor_and_reminders_follow_windows(make_script, fake_mailer):
    now = datetime.now(CENTRAL)
    event = {"Id": 9, "Name": "CNC", "StartDate": wa_date(now + timedelta(days=2, hours=1)),
             "PendingRegistrationsCount": 0,
             "Tags": ["instructor_name:Ada Lovelace", "instructor_email:ada@example.org"]}
    reg = registration(3, event, now - timedelta(days=5), paid=20,
                       fields=[{"SystemCode": "", "FieldName": "WaiverLink", "Value": "x"}])
    db = FakeDb()
    script = make_script(FakeWa([event], {9: [reg]}), db)
    script.Run()
    subjects = [sent[1] for sent in fake_mailer.sent]
    assert subjects[0] == "classConfirmation for Ada"
    # 2 days out: inside the 3-day window, not yet inside the 1-day window -> reminder 2 only
    assert subjects.count("eventReminder for Jane") == 1
    assert (9, 2) in db.sent
    assert (9, 1) not in db.sent
    fake_mailer.sent.clear()
    script.Run()
    assert fake_mailer.sent == []


def test_upcoming_events_failure_raises(make_script):
    script = make_script(FakeWa(False, {}), FakeDb())
    with pytest.raises(ConnectionError):
        script.Run()


def test_registrant_lookup_failure(make_script):
    wa = FakeWa([], {})
    script = make_script(wa, FakeDb())
    script.load_settings()
    script.db = FakeDb()
    wa.registrants = {1: False}
    events = [{"Id": 1, "Name": "x", "StartDate": wa_date(datetime.now(CENTRAL)), "PendingRegistrationsCount": 1}]
    assert script.ProcessUnpaidRegistrants(events) is False
    assert script.SendWaiverReminders(events) is False
    assert script.FilterClassesWithNoCheckinVolunteer([{"Tags": ["checkin:x"]}, {"Tags": []}]) == [{"Tags": []}]
