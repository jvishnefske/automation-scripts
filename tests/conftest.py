import configparser
import secrets

import pytest

import mailer


class FakeMailer(mailer.MailBot):
    """MailBot that records messages instead of talking SMTP."""

    def __init__(self):
        super().__init__("bot@example.org", secrets.token_hex(8), "smtp.example.org", 465)
        self.sent = []

    def send(self, to_addrs, subj, body, test=False):
        self.sent.append((to_addrs, subj, body, test))
        return True


class FakeState(dict):
    """StateStore in memory; the action log goes to ``log``."""

    def __init__(self, known=()):
        super().__init__(known)
        self.log = []

    save = dict.__setitem__

    def log_action(self, event_name, registrant_name, registrant_email, action):
        self.log.append((event_name, registrant_name, registrant_email, action))


@pytest.fixture
def config(tmp_path):
    cfg = configparser.ConfigParser()
    templates = tmp_path / "templates"
    templates.mkdir()
    for name in ("waiverReminder", "pre-warningTemplate", "warningTemplate", "cancellationTemplate",
                 "classConfirmation", "eventReminder", "classSurveyRequest"):
        (templates / f"{name}.txt").write_text(f"{name} for {{FirstName}}----Hello {{FirstName}}, {{EventName}}\n")
    cfg.read_dict({
        "email": {"username": "bot@example.org", "password": secrets.token_hex(8), "server": "smtp.example.org",
                  "port": "465", "displayName": "MakeICT Bot", "adminAddress": "admin@example.org"},
        "api": {"key": secrets.token_hex(8)},
        "smartwaiver": {"api_key": secrets.token_hex(8)},
        "discourse_api": {"site": "https://forum.example.org", "username": "bot", "key": secrets.token_hex(8)},
        "script": {"debug": "false", "timezone": "America/Chicago"},
        "thresholds": {"unpaidCutOff": "7", "unpaidBuffer": "24", "noShowDrop": "1", "nagBuffer": "10",
                       "enforcementDate": "05-02-16 -0500", "reminderDays": "7,3,1"},
        "files": {**{name: str(templates / f"{name}.txt") for name in (
                      "waiverReminder", "pre-warningTemplate", "warningTemplate", "cancellationTemplate",
                      "classConfirmation", "eventReminder", "classSurveyRequest")}},
    })
    return cfg


@pytest.fixture
def fake_mailer(monkeypatch):
    instance = FakeMailer()
    monkeypatch.setattr("automationscript.mailer_from_config", lambda _config: instance)
    return instance
