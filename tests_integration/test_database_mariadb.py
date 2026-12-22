"""Database against a real MariaDB (CI starts one; set AS_DB_* to run locally)."""

import os

import pymysql
import pytest

from database import Database


@pytest.fixture
def db():
    params = {"db_name": os.environ["AS_DB_NAME"], "username": os.environ["AS_DB_USER"],
              "password": os.environ["AS_DB_PASSWORD"], "host": os.environ.get("AS_DB_HOST", "127.0.0.1"),
              "port": int(os.environ.get("AS_DB_PORT", "3306"))}
    database = Database(**params)
    connection = pymysql.connect(host=params["host"], port=params["port"], user=params["username"],
                                 password=params["password"], database=params["db_name"], autocommit=True)
    yield database
    with connection.cursor() as cursor:
        for statement in ("DELETE FROM UNPAID_REGISTRATIONS", "DELETE FROM EVENT_CHECKINS", "DELETE FROM ACTION_LOG"):
            cursor.execute(statement)
    connection.close()


def test_round_trip(db):
    hostile = "O'Brien\\'); DROP TABLE ACTION_LOG; --"
    db.AddEntry(hostile, "Doe", "jane@example.org", 1, 99)
    db.SetFirstNagSent(99)
    rows = db.GetEntryByRegistrationID(99)
    assert rows[0][0] == hostile
    assert rows[0][5] == 1
    db.AddEventToDB(5)
    assert not db.GetFirstEventNagSent(5)
    db.SetFirstEventNagSent(5)
    assert db.GetFirstEventNagSent(5) == 1
    assert db.GetOneEventField(404, "FINAL_NAG_SENT") is None
    db.AddLogEntry("Event", hostile, "jane@example.org", "test")
    assert db.GetLog()[0][2] == hostile
    # Creating the helper again must not fail on the existing tables.
    Database(os.environ["AS_DB_NAME"], os.environ["AS_DB_USER"], os.environ["AS_DB_PASSWORD"],
             os.environ.get("AS_DB_HOST", "127.0.0.1"), int(os.environ.get("AS_DB_PORT", "3306")))
