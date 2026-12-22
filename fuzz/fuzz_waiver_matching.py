"""Fuzz waiver-to-contact matching (waiver_matching.py).

Input: UTF-8 text split on NUL into ``email``, ``contact address``, ``waiver tag``.
"""
import sys
from urllib.parse import unquote

import atheris

with atheris.instrument_imports():
    from waiver_matching import (
        email_filter,
        emails_match,
        normalize_email,
        parse_wa_id_tag,
        select_contact,
    )

PREFIX = "'e-Mail' eq '"


def _unquote_literal(expression):
    """Undo wa_string_literal for an ``'e-Mail' eq '...'`` expression, or fail the oracle."""
    assert expression.startswith(PREFIX), expression
    assert expression.endswith("'"), expression
    body = expression[len(PREFIX):-1]
    # Inside the literal every quote must be doubled; a lone quote would end the string early.
    assert body.replace("''", "").count("'") == 0, expression
    return body.replace("''", "'")


def fuzz_one_input(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return
    parts = (text.split("\x00") + ["", "", ""])[:3]
    email, other, tag = parts

    normal = normalize_email(email)
    if normal is not None:
        assert normalize_email(normal) == normal  # canonical form is a fixed point
        assert emails_match(email, normal)
        assert _unquote_literal(unquote(email_filter(normal))) == normal
    assert emails_match(email, other) == emails_match(other, email)
    if emails_match(email, other):
        assert normalize_email(other) == normal

    contact = {"Id": 1, "Email": other, "FieldValues": [{"SystemCode": "AdditionalEmails", "Value": tag}]}
    chosen = select_contact([contact], email)
    assert chosen is None or chosen is contact
    if chosen is None and normal is not None:
        assert not emails_match(email, other)

    wa_id = parse_wa_id_tag([tag])
    if wa_id is not None:
        assert type(wa_id) is int
        assert 0 <= wa_id < 10**10


def main():
    atheris.Setup(sys.argv, fuzz_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
