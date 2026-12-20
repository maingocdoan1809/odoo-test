"""Fake email for a testcase: an incoming message handed to Odoo's own mail processing, and a check of the outgoing queue.

Incoming (`data.mail_in`, inside o.setup(), approved as mail.thread message_process): the message is built here and given to
`mail.thread.message_process`, the call Odoo's mail gateway makes for a real incoming mail, so aliases, threading and
creation of records behave as they do for a real mail. Nothing is sent over the network.
Outgoing (`o.mail.expect_outgoing`): read on the screen, in Odoo's Emails list (the queue). An active outgoing mail server could
send test mails for real: that is written in the run log (`warnings`), the case still runs.
"""
import datetime as dt
from email.message import EmailMessage
from email.utils import format_datetime

QUEUE_ACTION = "mail.action_view_mail_mail"


def active_servers(rpc):
    """Active outgoing mail servers: a test mail may really be sent through one. Reported in the run log, never a reason to stop."""
    rows = rpc.search_read("ir.mail_server", [["active", "=", True]], ["name", "smtp_host"], limit=5)
    return [f"{r['name']} ({r.get('smtp_host')})" for r in rows]


def build(*, subject, body, sender, to, message_id, cc=None, in_reply_to=None, references=None, attachments=None):
    msg = EmailMessage()
    msg["Message-Id"] = message_id
    msg["Date"] = format_datetime(dt.datetime.now(dt.timezone.utc))
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    if cc:
        msg["Cc"] = cc
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    msg.set_content(body)
    for name, content in (attachments or {}).items():
        data = content if isinstance(content, bytes) else str(content).encode("utf-8")
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return msg


class MailSim:
    """o.mail"""

    def __init__(self, o):
        self.o = o

    def expect_outgoing(self, *, subject, state=None, to=None):
        """Open the Emails queue (newest first) and check a mail with this subject, and optionally its state label as the list shows
        it ("Outgoing", "Sent", "Delivery Failed"), is on the first page. `to=` opens the one row with that subject and checks
        the recipient on its form: the list has no recipient column, and the subject must then match exactly one row.
        No search box is used: the queue's search view has no Subject entry (Odoo 19 offers Email, Author, To)."""
        o = self.o
        o.open(QUEUE_ACTION)
        o.expect_rows(contains=[x for x in (subject, state) if x])
        if to:
            o.list.open_row(subject)
            o.expect_text(to)
