import io
import json
import os
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

import pytest

import ArchiveInactive
import Dispatcher
import PayCalc
import SendClassFollowup
import SyncDiscourseGroups
import UpcomingEvents
from tests.conftest import FakeState


class BaseWa:
    def ConnectAPI(self, key):
        return True

    def DateTimeToWADate(self, value):
        return value.strftime("%Y-%m-%dT%H:%M:%S")

    def WADateToDateTime(self, value):
        return datetime.fromisoformat(value)


def test_archive_inactive(config, fake_mailer, monkeypatch):
    class Wa(BaseWa):
        updated = []

        def GetFilteredContacts(self, query):
            self.query = query
            return [{"Id": 1}, {"Id": 2}, {"Id": 3}]

        def GetContactById(self, contact_id):
            return {1: {"MembershipLevel": {"Name": "Non-Member"}}, 2: {"MembershipLevel": {"Name": "Monthly"}},
                    3: False}[contact_id]

        def UpdateContactField(self, contact_id, field, value):
            self.updated.append((contact_id, field, value))

    wa = Wa()
    monkeypatch.setattr(ArchiveInactive, "WaApiClient", lambda: wa)
    assert ArchiveInactive.ChildScript("Archiver", config=config).Run() == [1]
    assert wa.updated == [(1, "Archived", True)]
    assert "'Archived'+eq+'False'" in wa.query
    wa.GetFilteredContacts = lambda query: False
    archiver = ArchiveInactive.ChildScript("Archiver", config=config)
    with pytest.raises(ConnectionError):
        archiver.Run()


def test_class_followup_sends_once(config, fake_mailer, monkeypatch):
    class Wa(BaseWa):
        def GetEventsByDate(self, start, end):
            return [{"Id": 1, "Name": "Laser & Wood "}]

        def GetRegistrantsByEventID(self, event_id, checked_in=None):
            fields = [{"SystemCode": "Email", "Value": "a@example.org"}, {"SystemCode": "FirstName", "Value": "Al"}]
            return [{"Id": 10, "RegistrationFields": fields},
                    {"Id": 11, "RegistrationFields": [{"SystemCode": "Email", "Value": ""}]}]

    monkeypatch.setattr(SendClassFollowup, "WaApiClient", Wa)
    state = FakeState()
    monkeypatch.setattr(SendClassFollowup, "StateStore", lambda: state)
    script = SendClassFollowup.ChildScript("Followup", config=config)
    assert script.SendSurveys() == 1
    assert fake_mailer.sent[0][2].startswith("Hello Al, Laser & Wood")
    assert script.SendSurveys() == 0
    assert state == {"survey-10": True}
    assert SendClassFollowup.survey_link("A & B").endswith("A+%26+B")
    script.Run()


def test_discourse_sync(config, fake_mailer, monkeypatch):
    class Wa(BaseWa):
        def GetAllContacts(self):
            return [{"Id": 1, "Email": "Member@Example.org", "Status": "Active", "MembershipEnabled": True,
                     "MembershipLevel": {"Name": "Monthly"}},
                    {"Id": 2, "Email": "lapsed@example.org", "Status": "Lapsed",
                     "MembershipLevel": {"Name": "Monthly"}}]

    discourse = mock.Mock()
    discourse._get.side_effect = lambda path: {
        "/groups/MakeICT_Members.json": {"group": {"id": 77}},
        "/directory_items.json?period=all&order=post_count": {
            "directory_items": [{"user": {"id": 1}}, {"user": {"id": 2}}, {"user": {"id": 3}}],
            "meta": {"total_rows_directory_items": 3}},
    }[path]
    users = {1: {"id": 1, "username": "mem", "primary_group_id": None},
             2: {"id": 2, "username": "old", "primary_group_id": 77},
             3: {"id": 3, "username": "stay", "primary_group_id": 77}}
    discourse.user_all.side_effect = lambda user_id: dict(users[user_id])
    discourse.user_emails.side_effect = lambda name: {
        "mem": {"email": "member@example.org", "secondary_emails": []},
        "old": {"email": "lapsed@example.org", "secondary_emails": []},
        "stay": {"email": "x@example.org", "secondary_emails": ["MEMBER@example.org"]}}[name]
    monkeypatch.setattr(SyncDiscourseGroups, "WaApiClient", Wa)
    monkeypatch.setattr(SyncDiscourseGroups, "DiscourseClient", lambda *a, **k: discourse)
    script = SyncDiscourseGroups.ChildScript("Discourse", config=config)
    script.sleep = lambda _s: None
    script.Run()
    discourse.add_group_member.assert_called_once_with(77, "mem")  # matched despite different case
    discourse.delete_group_member.assert_called_once_with(77, 2)
    discourse.add_group_member.side_effect = SyncDiscourseGroups.DiscourseClientError("no")
    assert script.SyncUser({"username": "z", "primary_group_id": None}, [Wa().GetAllContacts()[0]]) == "failed"
    assert script.SyncUser({"username": "z", "id": 5, "primary_group_id": None}, []) == "skipped"


def test_paycalc_math():
    assert PayCalc.previous_month(date(2024, 1, 15)) == (date(2023, 12, 1), date(2024, 1, 1))
    assert PayCalc.previous_month(date(2024, 3, 31)) == (date(2024, 2, 1), date(2024, 3, 1))
    member = {"RegistrationType": {"Name": "MakeICT Members"}, "RegistrationFee": 40}
    non_member = {"RegistrationType": {"Name": "Non-Members"}, "RegistrationFee": 45}
    cheap = {"RegistrationType": {"Name": "Non-Members"}, "RegistrationFee": 3}
    other = {"RegistrationType": {"Name": "Staff"}, "RegistrationFee": 10}
    assert PayCalc.event_payment("Intro to Lathe", [member, non_member, cheap, other], 2) == (40 + 40) * 0.75
    assert PayCalc.event_payment("Woodshop Authorization", [member], 2.6) == 45
    assert PayCalc.event_payment("Safety Class", [], 3) == 0
    assert PayCalc.event_payment("Safety Class", [member], 0.2) == 15
    assert PayCalc.instructor_from_tags(["host_name:Bo", "host_email:bo@example.org", "x"]) == \
        ("Bo", "bo@example.org")


def test_paycalc_csv_and_main(config, tmp_path, monkeypatch):
    class Wa(BaseWa):
        def GetEventsByDate(self, start, end):
            return [{"Id": 1, "Name": "Lathe", "StartDate": "2024-02-03T10:00:00", "EndDate": "2024-02-03T12:00:00",
                     "Tags": ["instructor_name:Bo", "instructor_email:bo@example.org"]},
                    {"Id": 2, "Name": "Mystery", "StartDate": "2024-02-04T10:00:00",
                     "EndDate": "2024-02-04T11:00:00", "Tags": []}]

        def GetRegistrantsByEventID(self, event_id):
            return [{"RegistrationType": {"Name": "MakeICT Members"}, "RegistrationFee": 20, "PaidSum": 10,
                     "Event": {"Name": "Lathe"}, "Contact": {"Name": "Doe, J"}, "IsCheckedIn": True}]

    monkeypatch.setattr(PayCalc, "load_config", lambda: config)
    monkeypatch.chdir(tmp_path)
    assert PayCalc.main(["--start", "2024-02-01", "--end", "2024-03-01", "--output-dir", "out"],
                        api_factory=Wa) == 0
    text = (tmp_path / "out" / "Instructor Payments February 2024.csv").read_text()
    assert "Bo,bo@example.org,02-03,Lathe,15.0" in text
    assert PayCalc.UNKNOWN_INSTRUCTOR in text
    buffer = io.StringIO()
    PayCalc.write_payments_csv(buffer, [])
    assert buffer.getvalue().startswith("Name,Email")


def test_paycalc_crash_mails_admin(config, monkeypatch, tmp_path):
    class Wa(BaseWa):
        def GetEventsByDate(self, start, end):
            raise RuntimeError("api down")

    sent = []
    monkeypatch.setattr(PayCalc, "load_config", lambda: config)
    monkeypatch.setattr(PayCalc, "mailer_from_config", lambda cfg: SimpleNamespace(send=lambda *a: sent.append(a)))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError):
        PayCalc.main(["--output-dir", "."], api_factory=Wa)
    assert sent[0][1] == "Payment Calculator Crash"


def test_paycalc_output_dir_stays_inside_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = os.path.realpath(tmp_path)
    assert PayCalc.confined_path(".") == root
    assert PayCalc.confined_path("a/b") == os.path.join(root, "a", "b")
    assert PayCalc.confined_path(str(tmp_path / "c")) == os.path.join(root, "c")
    (tmp_path / "link").symlink_to(tmp_path.parent)
    assert PayCalc.confined_path("f.csv", base=str(tmp_path / "c")) == os.path.join(root, "c", "f.csv")
    for escape in ("..", "../elsewhere", "/etc", "a/../../x", "link"):
        with pytest.raises(ValueError, match="inside"):
            PayCalc.confined_path(escape)


def test_paycalc_refuses_output_dir_outside(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exit_info:
        PayCalc.parse_args(["--output-dir", "../outside"])
    assert exit_info.value.code == 2


def test_upcoming_events(config, monkeypatch):
    class Wa(BaseWa):
        def GetUpcomingEvents(self):
            return [{"Id": 2, "Name": "B", "StartDate": "2024-02-03T18:00:00", "AccessLevel": "Public"},
                    {"Id": 1, "Name": "A", "StartDate": "2024-02-03T09:00:00", "AccessLevel": "Public"},
                    {"Id": 3, "Name": "Hidden", "StartDate": "2024-02-04T09:00:00", "AccessLevel": "AdminOnly"},
                    {"Id": 4, "Name": "C", "StartDate": "2024-02-05T09:00:00", "AccessLevel": "Public"}]

    config.read_dict({"mailgun": {"site": "mg.example.org", "api_key": "k"}})
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None)

    monkeypatch.setattr(UpcomingEvents, "load_config", lambda: config)
    assert UpcomingEvents.main(api_factory=Wa, post=post) == 0
    url, kwargs = calls[0]
    assert url == "https://api.mailgun.net/v3/mg.example.org/messages"
    assert kwargs["timeout"] == 30
    days = json.loads(kwargs["data"]["h:X-Mailgun-Variables"])["events"]
    assert [d["date"] for d in days] == ["Feb 03", "Feb 05"]
    assert [e["name"] for e in days[0]["events"]] == ["A", "B"]


def test_dispatcher_registers_every_job(config, fake_mailer):
    created = []

    class FakeScript:
        def __init__(self, name, config=None):
            created.append(name)

        def Run(self):
            return None

    class FakeScheduler:
        def __init__(self, timezone=None):
            self.timezone = timezone
            self.jobs = []
            self.listeners = []

        def add_listener(self, listener, mask):
            self.listeners.append(listener)

        def add_job(self, func, trigger, **kwargs):
            self.jobs.append((trigger, kwargs))

    scheduler = Dispatcher.build_scheduler(config, fake_mailer, import_module=lambda name: SimpleNamespace(
        ChildScript=FakeScript), scheduler_factory=FakeScheduler)
    assert [job[1]["id"] for job in scheduler.jobs] == [job[0] for job in Dispatcher.JOBS]
    assert created == [job[1] for job in Dispatcher.JOBS]
    assert scheduler.timezone == "America/Chicago"
    listener = scheduler.listeners[0]
    listener(SimpleNamespace(exception=ValueError("bad"), traceback="tb", job_id="WaiverCheck"))
    listener(SimpleNamespace(exception=None, job_id="WaiverCheck"))
    assert fake_mailer.sent == [(["admin@example.org"], "A script has crashed!",
                                 "The following exception was thrown:\r\n\r\nbad\r\n\r\ntb", False)]


def test_dispatcher_main_reports_startup_failure(config, fake_mailer, monkeypatch):
    monkeypatch.setattr(Dispatcher, "load_config", lambda: config)
    monkeypatch.setattr(Dispatcher, "mailer_from_config", lambda cfg: fake_mailer)
    monkeypatch.setattr(Dispatcher, "build_scheduler", mock.Mock(side_effect=RuntimeError("boom")))
    assert Dispatcher.main() == 1
    assert fake_mailer.sent[0][1] == "Dispatcher script has crashed!"
    fake_scheduler = mock.Mock()
    monkeypatch.setattr(Dispatcher, "build_scheduler", lambda cfg, m: fake_scheduler)
    monkeypatch.setattr(Dispatcher.signal, "signal", lambda *a: None)
    assert Dispatcher.main() == 0
    fake_scheduler.start.assert_called_once()


def test_notify_swallows_mail_errors(config):
    broken = SimpleNamespace(send=mock.Mock(side_effect=OSError("smtp down")))
    Dispatcher.notify(broken, config, "s", "m")

