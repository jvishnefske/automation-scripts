#!/usr/bin/env python3
"""Long-running scheduler that runs the automation scripts and mails the admin on failures."""

import logging
import signal
import sys
import traceback

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED
from apscheduler.schedulers.blocking import BlockingScheduler

from automationscript import mailer_from_config
from automationscript.config import enter_install_directory, load_config

log = logging.getLogger("dispatcher")

# (module, display name, trigger, trigger arguments)
JOBS = (
    ("WaiverCheck", "Waiver Check", "interval", {"minutes": 60}),
    ("RegistrationMonitor", "Registration Monitor", "interval", {"minutes": 10}),
    ("SendClassFollowup", "Class Followup", "cron", {"hour": 12}),
    ("ArchiveInactive", "Archiver", "cron", {"hour": 1}),
    ("SyncDiscourseGroups", "Discourse Sync", "cron", {"hour": 4}),
)


def notify(mailer, config, subject, message):
    try:
        mailer.send([config.get("email", "adminAddress")], subject, message)
    except Exception:
        log.exception("Could not send the '%s' notification", subject)


def make_listener(mailer, config):
    def result_listener(event):
        if event.exception:
            log.error("Job %s crashed: %s", event.job_id, event.exception)
            message = f"The following exception was thrown:\r\n\r\n{event.exception}\r\n\r\n{event.traceback}"
            notify(mailer, config, "A script has crashed!", message)
        else:
            log.info("Job %s finished", event.job_id)

    return result_listener


def build_scheduler(config, mailer, import_module=__import__, scheduler_factory=BlockingScheduler):
    """Create every script and register its job; returns the configured scheduler."""
    scheduler = scheduler_factory(timezone=config.get("script", "timezone", fallback="America/Chicago"))
    scheduler.add_listener(make_listener(mailer, config), EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)
    for module_name, name, trigger, trigger_args in JOBS:
        script = import_module(module_name).ChildScript(name, config=config)
        scheduler.add_job(
            script.Run, trigger, id=module_name, name=name, coalesce=True, max_instances=1, **trigger_args
        )
    return scheduler


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    enter_install_directory(config)
    mailer = mailer_from_config(config)
    try:
        scheduler = build_scheduler(config, mailer)
    except Exception:
        notify(mailer, config, "Dispatcher script has crashed!", traceback.format_exc())
        log.exception("Dispatcher failed to start")
        return 1
    notify(mailer, config, "Dispatcher script has restarted!", "Dispatcher started")
    signal.signal(signal.SIGTERM, lambda *_: scheduler.shutdown(wait=False))
    log.info("starting scheduler")
    scheduler.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
