import secrets
import smtplib
from unittest import mock

import pytest

import automationscript
import mailer
from automationscript.config import apply_env_overrides, load_config, state_path
from database import Database


def test_env_overrides_win_and_create_sections(tmp_path):
    ini = tmp_path / "c.ini"
    ini.write_text("[email]\nusername = a@example.org\n")
    db_secret = secrets.token_hex(8)
    cfg = load_config(str(ini), environ={"AUTOMATION__EMAIL__USERNAME": "b@example.org",
                                         "AUTOMATION__Database__Password": db_secret, "AUTOMATION__bad": "x",
                                         "UNRELATED": "y"})
    assert cfg.get("email", "username") == "b@example.org"
    assert cfg.get("database", "password") == db_secret


def test_apply_env_overrides_counts():
    import configparser
    cfg = configparser.ConfigParser()
    assert apply_env_overrides(cfg, {"AUTOMATION__A__B": "1", "AUTOMATION____X": "2"}) == 1


def test_state_path_creates_directory(config, tmp_path):
    path = state_path(config, "x.txt")
    assert path.startswith(str(tmp_path / "state"))


def test_connect_wild_apricot_retries_then_raises():
    api = mock.Mock()
    api.ConnectAPI.side_effect = [False, True]
    assert automationscript.connect_wild_apricot(api, "k", sleep=lambda _s: None) is api
    api.ConnectAPI.side_effect = None
    api.ConnectAPI.return_value = False
    with pytest.raises(ConnectionError):
        automationscript.connect_wild_apricot(api, "k", attempts=2, sleep=lambda _s: None)


def test_script_base_runs_and_reports(config, fake_mailer):
    class Boom(automationscript.Script):
        def Run(self):
            raise RuntimeError("x")

    boom = Boom("boom", config=config)
    with pytest.raises(RuntimeError):
        boom.RunAndNotify()
    automationscript.Script("noop", config=config).RunAndNotify()


def test_render_template_and_header_injection():
    subject, body = mailer.render_template("Hi {FirstName}\nBcc: evil@example.org----Body {FirstName}",
                                           {"FirstName": "Jo"})
    assert subject == "Hi Jo Bcc: evil@example.org"
    assert body == "Body Jo"
    with pytest.raises(ValueError):
        mailer.render_template("no separator", {})


def test_mailbot_send_and_reconnect(monkeypatch):
    servers = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            self.sent = []
            servers.append(self)

        def ehlo(self):
            return 250

        def login(self, user, password):
            return 235

        def send_message(self, msg, from_addr=None, to_addrs=None):
            if len(servers) == 1 and not self.sent:
                self.sent.append(None)
                raise smtplib.SMTPServerDisconnected("gone")
            self.sent.append((msg, to_addrs))

        def quit(self):
            raise smtplib.SMTPServerDisconnected("gone")

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)
    bot = mailer.MailBot("bot@example.org", secrets.token_hex(8), "smtp.example.org", "465")
    bot.setDisplayName("Events\r\nBcc: x@example.org")
    bot.setFromAddress("events@example.org")
    bot.setAdminAddress("admin@example.org")
    assert bot.send("jo@example.org", "Hello\nthere", "Body")
    msg, to = servers[-1].sent[-1]
    assert to == ["jo@example.org"]
    assert msg["Subject"] == "Hello there"
    assert "\n" not in msg["From"]
    bot.send(["jo@example.org"], "s", "b", test=True)
    assert servers[-1].sent[-1][1] == ["admin@example.org"]
    assert bot.SendTemplate("jo@example.org", "S {x}----B", {"x": 1}) == "S 1"
    bot.disconnect()
    bot.disconnect()


class FakeCursor:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=None):
        self.log.append((sql, args))

    def fetchall(self):
        return [(True,)]


class FakeConnection:
    def __init__(self, log):
        self.log = log

    def cursor(self):
        return FakeCursor(self.log)

    def close(self):
        self.log.append(("close", None))


def test_database_uses_bound_parameters():
    log = []
    db = Database("d", "u", "p", connect=lambda **_kw: FakeConnection(log))
    log.clear()
    db.AddEntry("Robert'); DROP TABLE x;--", "L", "e@example.org", "5", 9)
    db.SetFirstNagSent(9)
    db.SetLastNagSent(9)
    db.SetRegistrationDeleted(9, False)
    db.AddEventToDB(3)
    db.SetFirstEventNagSent(3)
    db.SetSecondEventNagSent(3)
    db.SetThirdEventNagSent(3)
    assert db.GetFirstEventNagSent(3) is True
    assert db.GetSecondEventNagSent(3) is True
    assert db.GetThirdEventNagSent(3) is True
    assert db.GetEntryByRegistrationID(9) == [(True,)]
    assert db.GetEntryByEventID(3) == [(True,)]
    assert db.GetAll() == [(True,)]
    db.AddLogEntry("Event", "Name", "e@example.org", "did it")
    assert db.GetLog() == [(True,)]
    statements = [entry for entry in log if entry[0] != "close"]
    assert statements[0] == ("INSERT INTO UNPAID_REGISTRATIONS (FIRST_NAME, LAST_NAME, EMAIL, USER_ID, "
                             "REGISTRATION_ID) VALUES (%s, %s, %s, %s, %s)",
                             ("Robert'); DROP TABLE x;--", "L", "e@example.org", 5, 9))
    assert all("DROP" not in sql for sql, _ in statements)
    with pytest.raises(KeyError):
        db.UpdateEntryByRegistrationID(9, "EMAIL = 'x', FIRST_NAME", 1)


def test_database_from_config(config):
    with mock.patch("database.pymysql.connect") as connect:
        Database.from_config(config)
    assert connect.call_args.kwargs["host"] == "localhost"
    assert connect.call_args.kwargs["database"] == "automation"


def test_example_config_is_complete():
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = load_config(os.path.join(root, "example_config.ini"), environ={})
    for option in ("pre-warningTemplate", "warningTemplate", "cancellationTemplate", "waiverReminder",
                   "classConfirmation", "eventReminder", "classSurveyRequest"):
        assert os.path.isfile(os.path.join(root, cfg.get("files", option))), option
    assert cfg.get("email", "password") == ""
    assert [int(day) for day in cfg.get("thresholds", "reminderDays").split(",")] == [7, 3, 1]
