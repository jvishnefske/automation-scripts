"""Fuzz the Smartwaiver API response parsers (smartwaiver_client.py).

Input: a JSON document; the first byte picks the summaries or the single-waiver parser.
"""
import json
import sys

import atheris

with atheris.instrument_imports():
    from smartwaiver_client import WAIVER_ID_PATTERN, SmartwaiverError, parse_summaries, parse_waiver


def _check_id(waiver_id):
    # Waiver ids end up in a URL path, so only the expected alphabet may come out.
    assert WAIVER_ID_PATTERN.fullmatch(waiver_id), waiver_id


def fuzz_one_input(data):
    if not data:
        return
    try:
        body = json.loads(data[1:].decode("utf-8"))
    except (ValueError, RecursionError):
        return
    try:
        if data[0] & 1:
            waiver = parse_waiver(body)
            _check_id(waiver.waiver_id)
            assert isinstance(waiver.email, str)
        else:
            for summary in parse_summaries(body):
                _check_id(summary.waiver_id)
                assert isinstance(summary.created_on, str)
                assert isinstance(summary.is_minor, bool)
                assert all(isinstance(tag, str) for tag in summary.tags)
    except SmartwaiverError:
        return


def main():
    atheris.Setup(sys.argv, fuzz_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
