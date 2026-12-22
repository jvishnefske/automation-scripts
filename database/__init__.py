"""MySQL/MariaDB bookkeeping for the registration monitor (PyMySQL, parameterised SQL)."""

import pymysql

TABLES = {
    "UNPAID_REGISTRATIONS": """CREATE TABLE IF NOT EXISTS UNPAID_REGISTRATIONS (
        FIRST_NAME VARCHAR(255),
        LAST_NAME VARCHAR(255),
        EMAIL VARCHAR(255),
        USER_ID INT,
        REGISTRATION_ID INT,
        INITIAL_NAG_SENT BOOLEAN,
        FINAL_NAG_SENT BOOLEAN,
        REGISTRATION_DELETED BOOLEAN
    )""",
    "EVENT_CHECKINS": """CREATE TABLE IF NOT EXISTS EVENT_CHECKINS (
        EVENT_ID INT,
        VOLUNTEER_EMAIL VARCHAR(255),
        INITIAL_NAG_SENT BOOLEAN,
        MIDDLE_NAG_SENT BOOLEAN,
        FINAL_NAG_SENT BOOLEAN
    )""",
    "ACTION_LOG": """CREATE TABLE IF NOT EXISTS ACTION_LOG (
        TIME_STAMP TIMESTAMP,
        EVENT_NAME VARCHAR(255),
        REGISTRANT_NAME VARCHAR(255),
        REGISTRANT_EMAIL VARCHAR(255),
        ACTION VARCHAR(255)
    )""",
}

# Column names cannot be bound as parameters, so every statement that names a column
# picks it from one of these fixed statements.
_SET_REGISTRATION_FLAG = {
    "INITIAL_NAG_SENT": "UPDATE UNPAID_REGISTRATIONS SET INITIAL_NAG_SENT = %s WHERE REGISTRATION_ID = %s",
    "FINAL_NAG_SENT": "UPDATE UNPAID_REGISTRATIONS SET FINAL_NAG_SENT = %s WHERE REGISTRATION_ID = %s",
    "REGISTRATION_DELETED": "UPDATE UNPAID_REGISTRATIONS SET REGISTRATION_DELETED = %s WHERE REGISTRATION_ID = %s",
}
_SET_EVENT_FLAG = {
    "INITIAL_NAG_SENT": "UPDATE EVENT_CHECKINS SET INITIAL_NAG_SENT = %s WHERE EVENT_ID = %s",
    "MIDDLE_NAG_SENT": "UPDATE EVENT_CHECKINS SET MIDDLE_NAG_SENT = %s WHERE EVENT_ID = %s",
    "FINAL_NAG_SENT": "UPDATE EVENT_CHECKINS SET FINAL_NAG_SENT = %s WHERE EVENT_ID = %s",
}
_GET_EVENT_FLAG = {
    "INITIAL_NAG_SENT": "SELECT INITIAL_NAG_SENT FROM EVENT_CHECKINS WHERE EVENT_ID = %s",
    "MIDDLE_NAG_SENT": "SELECT MIDDLE_NAG_SENT FROM EVENT_CHECKINS WHERE EVENT_ID = %s",
    "FINAL_NAG_SENT": "SELECT FINAL_NAG_SENT FROM EVENT_CHECKINS WHERE EVENT_ID = %s",
}


class Database:
    def __init__(self, db_name, username, password, host="localhost", port=3306, connect=None):
        self._connect = connect or pymysql.connect
        self._params = {
            "host": host,
            "port": int(port),
            "user": username,
            "password": password,
            "database": db_name,
            "charset": "utf8mb4",
            "autocommit": True,
        }
        for statement in TABLES.values():
            self._execute(statement)

    @classmethod
    def from_config(cls, config):
        return cls(
            config.get("database", "name"),
            config.get("database", "username"),
            config.get("database", "password"),
            config.get("database", "host", fallback="localhost"),
            config.getint("database", "port", fallback=3306),
        )

    def _execute(self, sql, args=None, fetch=False):
        connection = self._connect(**self._params)
        try:
            with connection.cursor() as cursor:
                cursor.execute(sql, args)
                return cursor.fetchall() if fetch else None
        finally:
            connection.close()

    # Unpaid registrations
    def AddEntry(self, first_name, last_name, email, user_id, registration_id):
        self._execute(
            "INSERT INTO UNPAID_REGISTRATIONS (FIRST_NAME, LAST_NAME, EMAIL, USER_ID, REGISTRATION_ID) "
            "VALUES (%s, %s, %s, %s, %s)",
            (first_name, last_name, email, int(user_id), int(registration_id)),
        )

    def GetEntryByRegistrationID(self, reg_id):
        return self._execute(
            "SELECT * FROM UNPAID_REGISTRATIONS WHERE REGISTRATION_ID = %s", (int(reg_id),), fetch=True
        )

    def GetAll(self):
        return self._execute("SELECT * FROM UNPAID_REGISTRATIONS", fetch=True)

    def UpdateEntryByRegistrationID(self, reg_id, field, value):
        self._execute(_SET_REGISTRATION_FLAG[field], (bool(value), int(reg_id)))

    def SetFirstNagSent(self, reg_id, state=True):
        self.UpdateEntryByRegistrationID(reg_id, "INITIAL_NAG_SENT", state)

    def SetLastNagSent(self, reg_id, state=True):
        self.UpdateEntryByRegistrationID(reg_id, "FINAL_NAG_SENT", state)

    def SetRegistrationDeleted(self, reg_id, state=True):
        self.UpdateEntryByRegistrationID(reg_id, "REGISTRATION_DELETED", state)

    # Event check-ins
    def AddEventToDB(self, event_id):
        self._execute("INSERT INTO EVENT_CHECKINS (EVENT_ID) VALUES (%s)", (int(event_id),))

    def UpdateEventEntryByEventID(self, event_id, field, value):
        self._execute(_SET_EVENT_FLAG[field], (bool(value), int(event_id)))

    def SetFirstEventNagSent(self, event_id, state=True):
        self.UpdateEventEntryByEventID(event_id, "INITIAL_NAG_SENT", state)

    def SetSecondEventNagSent(self, event_id, state=True):
        self.UpdateEventEntryByEventID(event_id, "MIDDLE_NAG_SENT", state)

    def SetThirdEventNagSent(self, event_id, state=True):
        self.UpdateEventEntryByEventID(event_id, "FINAL_NAG_SENT", state)

    def GetEntryByEventID(self, event_id):
        return self._execute("SELECT * FROM EVENT_CHECKINS WHERE EVENT_ID = %s", (int(event_id),), fetch=True)

    def GetOneEventField(self, event_id, field):
        rows = self._execute(_GET_EVENT_FLAG[field], (int(event_id),), fetch=True)
        return rows[0][0] if rows else None

    def GetFirstEventNagSent(self, event_id):
        return self.GetOneEventField(event_id, "INITIAL_NAG_SENT")

    def GetSecondEventNagSent(self, event_id):
        return self.GetOneEventField(event_id, "MIDDLE_NAG_SENT")

    def GetThirdEventNagSent(self, event_id):
        return self.GetOneEventField(event_id, "FINAL_NAG_SENT")

    # Action log
    def AddLogEntry(self, event_name, registrant_name, registrant_email, action):
        self._execute(
            "INSERT INTO ACTION_LOG (TIME_STAMP, EVENT_NAME, REGISTRANT_NAME, REGISTRANT_EMAIL, ACTION) "
            "VALUES (UTC_TIMESTAMP(), %s, %s, %s, %s)",
            (event_name, registrant_name, registrant_email, action),
        )

    def GetLog(self):
        return self._execute("SELECT * FROM ACTION_LOG", fetch=True)
