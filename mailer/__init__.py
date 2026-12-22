"""Small SMTP helper used by the automation scripts."""

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

log = logging.getLogger(__name__)

TEMPLATE_SEPARATOR = "----"
SMTP_TIMEOUT = 60


def single_line(value):
    """Header values must not contain line breaks (header injection)."""
    return " ".join(str(value).splitlines()).strip()


def render_template(template_text, replacements):
    """Fill a ``subject----body`` template; return ``(subject, body)``."""
    text = template_text.format(**replacements)
    subject, sep, body = text.partition(TEMPLATE_SEPARATOR)
    if not sep:
        raise ValueError("email template has no '----' separator between subject and body")
    return single_line(subject), body


class MailBot:
    def __init__(self, email, password, address, port):
        self.email = email
        self.password = password
        self.address = address
        self.port = int(port)
        self.server = None
        self.display_name = None
        self.from_address = None
        self.admin_address = None

    def connect(self):
        context = ssl.create_default_context()
        self.server = smtplib.SMTP_SSL(self.address, self.port, context=context, timeout=SMTP_TIMEOUT)
        self.server.ehlo()
        self.server.login(self.email, self.password)

    def disconnect(self):
        if self.server is None:
            return
        try:
            self.server.quit()
        except smtplib.SMTPServerDisconnected:
            log.debug("SMTP server already disconnected")
        self.server = None

    def setDisplayName(self, name):
        self.display_name = name

    def setFromAddress(self, from_addr):
        self.from_address = from_addr

    def setAdminAddress(self, addr):
        self.admin_address = addr

    def build_message(self, to_addrs, subj, body):
        sender = self.from_address or self.email
        msg = EmailMessage()
        msg["From"] = formataddr((single_line(self.display_name), sender)) if self.display_name else sender
        msg["To"] = ", ".join(single_line(addr) for addr in to_addrs)
        msg["Subject"] = single_line(subj)
        msg.set_content(body)
        return msg

    def send(self, to_addrs, subj, body, test=False):
        if not isinstance(to_addrs, list):
            to_addrs = [to_addrs]
        if test:
            to_addrs = [self.admin_address]
        msg = self.build_message(to_addrs, subj, body)
        if self.server is None:
            self.connect()
        try:
            self.server.send_message(msg, from_addr=self.email, to_addrs=to_addrs)
        except (smtplib.SMTPSenderRefused, smtplib.SMTPServerDisconnected):
            log.warning("SMTP session was dropped; reconnecting once")
            self.disconnect()
            self.connect()
            self.server.send_message(msg, from_addr=self.email, to_addrs=to_addrs)
        return True

    def SendTemplate(self, to_address, template, replacements, test=False):
        """Send a ``subject----body`` template (text, or an open file) to ``to_address``."""
        if hasattr(template, "read"):
            template.seek(0)
            template = template.read()
        subject, body = render_template(template, replacements)
        self.send(to_address, subject, body, test)
        return subject
