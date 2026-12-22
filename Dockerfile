# syntax=docker/dockerfile:1
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN python -m pip install --no-cache-dir --only-binary ':all:' "pipenv==2026.14.3"
COPY Pipfile Pipfile.lock ./
RUN pipenv requirements --hash > requirements.txt \
 && python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --only-binary ':all:' --require-hashes --no-deps -r requirements.txt

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN groupadd --gid 10001 automation \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin automation \
 && mkdir -p /var/lib/automation-scripts \
 && chown 10001:10001 /var/lib/automation-scripts
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY *.py ./
COPY automationscript ./automationscript
COPY database ./database
COPY mailer ./mailer
COPY wildapricot_api ./wildapricot_api
COPY email_templates ./email_templates
COPY example_config.ini ./example_config.ini
# Settings: mount an INI at /etc/automation-scripts/config.ini and/or pass AUTOMATION__* env vars.
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AUTOMATION_CONFIG=/etc/automation-scripts/config.ini \
    AUTOMATION__FILES__INSTALLDIRECTORY=/app \
    AUTOMATION__FILES__STATEDIRECTORY=/var/lib/automation-scripts
USER 10001:10001
VOLUME ["/var/lib/automation-scripts"]
CMD ["python", "Dispatcher.py"]
