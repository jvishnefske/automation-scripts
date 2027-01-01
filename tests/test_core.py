import secrets
import smtplib
from unittest import mock

import pytest
import requests

import automationscript
import mailer
from automationscript.config import apply_env_overrides, load_config
from state_store import StateStore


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


def test_state_store_talks_to_the_sidecar(monkeypatch):
    monkeypatch.setenv("DAPR_HTTP_PORT", "3600")
    monkeypatch.setenv("DAPR_API_TOKEN", "t0k")
    session = mock.Mock(headers={})
    session.get.return_value = mock.Mock(content=b"")  # Dapr answers 204 for an unknown key
    store = StateStore(session)
    url = "http://127.0.0.1:3600/v1.0/state/automation-state"
    assert session.headers == {"dapr-api-token": "t0k"}
    assert store.get("event-3") is None
    session.get.return_value = mock.Mock(content=b"[]", **{"json.return_value": []})
    assert store.get("event-3") == []
    assert session.get.call_args.args == (f"{url}/event-3",)
    store.save("event-3", [1])
    session.post.assert_called_once_with(url, json=[{"key": "event-3", "value": [1]}], timeout=mock.ANY)
    store.log_action("Event", "Robert'); DROP TABLE x;--", "e@example.org", "did it")
    entry = session.post.call_args.kwargs["json"][0]
    assert entry["key"].startswith("log-20")
    assert entry["value"] == {"event": "Event", "registrant": "Robert'); DROP TABLE x;--", "email": "e@example.org",
                              "action": "did it"}


def test_state_store_reports_sidecar_errors():
    session = mock.Mock(headers={})
    session.get.return_value.content = b""
    store = StateStore(session)
    session.post.return_value.raise_for_status.side_effect = requests.HTTPError("500")
    with pytest.raises(requests.HTTPError):
        store.save("event-3", [])
    session.get.side_effect = requests.ConnectionError("no sidecar")
    with pytest.raises(requests.ConnectionError):
        StateStore(session)


def test_example_config_is_complete():
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = load_config(os.path.join(root, "example_config.ini"), environ={})
    for option in ("pre-warningTemplate", "warningTemplate", "cancellationTemplate", "waiverReminder",
                   "classConfirmation", "eventReminder", "classSurveyRequest"):
        assert os.path.isfile(os.path.join(root, cfg.get("files", option))), option
    assert cfg.get("email", "password") == ""
    assert [int(day) for day in cfg.get("thresholds", "reminderDays").split(",")] == [7, 3, 1]
