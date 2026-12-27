# MakeICT Automation Scripts

These scripts automate parts of running the MakeICT Makerspace. `Dispatcher.py` is a
long-running scheduler (APScheduler) that runs:

| Script | Schedule | What it does |
| --- | --- | --- |
| `WaiverCheck.py` | hourly | copies Smartwaiver waiver dates / DOB to the matching Wild Apricot contact |
| `RegistrationMonitor.py` | every 10 min | chases unpaid registrations, requests waivers, sends event reminders and instructor confirmations |
| `SendClassFollowup.py` | daily 12:00 | sends the class survey to everyone who checked in last week |
| `ArchiveInactive.py` | daily 01:00 | archives non-member contacts inactive for 18 months |
| `SyncDiscourseGroups.py` | daily 04:00 | keeps the Discourse members group in step with active members |

`PayCalc.py` (monthly instructor payments, `--start/--end`) and `UpcomingEvents.py`
(Mailgun newsletter) are run by hand.

Waiver matching compares e-mail addresses case-insensitively (`waiver_matching.py`), so a
waiver signed as `Jane.Doe@example.com` matches the contact `jane.doe@EXAMPLE.com`; when
Wild Apricot's own filter misses because of capitalisation, the contact is found by name and
confirmed by address.

Smartwaiver is read through `smartwaiver_client.py`, a small client for the two v4 API calls
the check needs (waiver list, one waiver without its PDF), with request timeouts and strict
response parsing. It replaces the `smartwaiver-sdk` package, which ships only as a source
archive whose `setup.py` needs `distutils` (removed in Python 3.12), so every dependency now
installs from wheels (`pip install --only-binary :all:`).

## Configuration

Copy `example_config.ini` to `config.ini` (or point `AUTOMATION_CONFIG` at it). Any option
can be overridden from the environment as `AUTOMATION__<SECTION>__<OPTION>`, which is how the
container gets its secrets (Wild Apricot / Smartwaiver / Mailgun / Discourse keys, SMTP and
database passwords) without writing them to a file. The database password is only ever
read from this configuration.

## Running

- Container (recommended): see `deploy/README.md` (signed image + gitless pull with Podman).
- Bare metal: `./install.sh` (creates the database from the `[database]` settings and a
  systemd unit that runs as an unprivileged `automation` user).

## Development

```sh
git submodule update --init
pipenv install --dev
pipenv run ruff check .
pipenv run bandit -c pyproject.toml -r . -x ./tests,./tests_integration,./fuzz,./wildapricot_api
pipenv run pytest
# integration tests need a MariaDB/MySQL database:
AS_DB_NAME=... AS_DB_USER=... AS_DB_PASSWORD=... pipenv run pytest tests_integration
```

CI (`.github/workflows/ci.yml`): ruff, bandit, pytest, MariaDB integration tests,
shellcheck, pip-audit, container build. `fuzz.yml` fuzzes the waiver matching and the Smartwaiver response parsers;
`publish.yml` publishes the signed image and deploy bundle from `master` (the default branch). `sonar.yml`
runs the unit tests with coverage and the SonarCloud scan (settings in `sonar-project.properties`; needs the
`SONAR_TOKEN` secret).
