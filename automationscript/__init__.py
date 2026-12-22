"""Base class for the scheduled automation scripts run by Dispatcher.py."""

import logging
import time
from datetime import UTC, datetime

from automationscript.config import enter_install_directory, load_config
from mailer import MailBot

log = logging.getLogger(__name__)


def mailer_from_config(config):
    mailer = MailBot(
        config.get("email", "username"),
        config.get("email", "password"),
        config.get("email", "server"),
        config.getint("email", "port"),
    )
    mailer.setDisplayName(config.get("email", "displayName", fallback=None))
    mailer.setAdminAddress(config.get("email", "adminAddress", fallback=None))
    return mailer


def connect_wild_apricot(api, key, attempts=5, delay=5.0, sleep=time.sleep):
    """Authenticate ``api`` with ``key``, retrying a few times; raise if it never succeeds."""
    for attempt in range(1, attempts + 1):
        if api.ConnectAPI(key):
            return api
        log.warning("Wild Apricot authentication failed (attempt %d of %d)", attempt, attempts)
        if attempt < attempts:
            sleep(delay)
    raise ConnectionError("could not authenticate with the Wild Apricot API")


class Script:
    """An automation script template: subclasses implement Setup() and Run()."""

    def __init__(self, name, config=None):
        self.name = name
        self.start_time = datetime.now(UTC)
        self.config = config if config is not None else load_config()
        enter_install_directory(self.config)
        self.mailer = mailer_from_config(self.config)
        self.Setup()

    @property
    def debug(self):
        return self.config.getboolean("script", "debug", fallback=False)

    def RunAndNotify(self):
        try:
            self.Run()
        except Exception:
            log.exception("The script '%s' crashed", self.name)
            raise
        log.info("The script '%s' ran successfully", self.name)

    def Setup(self):
        """Hook for subclasses; runs once when the script is created."""

    def Run(self):
        """Hook for subclasses; runs on every scheduled invocation."""
