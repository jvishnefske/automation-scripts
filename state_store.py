"""What the scripts have already done, kept in the Dapr state store of the sidecar next to them."""

import os
import uuid
from datetime import UTC, datetime

import requests

TIMEOUT = 30


class StateStore:
    def __init__(self, session=None):
        self._url = f"http://127.0.0.1:{os.environ.get('DAPR_HTTP_PORT', '3500')}/v1.0/state/automation-state"
        self._session = session or requests.Session()
        self._session.headers["dapr-api-token"] = os.environ.get("DAPR_API_TOKEN", "")
        self.get("ready")  # without its sidecar a script has to fail here, before it mails anyone

    def get(self, key):
        """The value saved under ``key``, or None."""
        response = self._session.get(f"{self._url}/{key}", timeout=TIMEOUT)
        response.raise_for_status()
        return response.json() if response.content else None

    def save(self, key, value):
        self._session.post(self._url, json=[{"key": key, "value": value}], timeout=TIMEOUT).raise_for_status()

    def log_action(self, event_name, registrant_name, registrant_email, action):
        now = datetime.now(UTC).isoformat()
        self.save(f"log-{now}-{uuid.uuid4().hex}", {"event": event_name, "registrant": registrant_name,
                                                    "email": registrant_email, "action": action})
