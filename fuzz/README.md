# Fuzzing

`fuzz_waiver_matching.py` ([atheris](https://github.com/google/atheris)) exercises
`waiver_matching.py`, the code that turns text typed into a Smartwaiver form into a Wild
Apricot lookup. Oracles:

- `normalize_email` is a fixed point (normalising twice changes nothing);
- `emails_match` is symmetric and agrees with `select_contact` (a contact whose address
  matches is always found, including addresses read from comma separated fields);
- the Wild Apricot `$filter` built from an address decodes back to exactly that address,
  with every quote doubled (no way to break out of the string literal);
- `parse_wa_id_tag` returns nothing or a non-negative id of at most 10 digits.

Seeds are in `corpus/waiver_matching/`; `regression_trailing_comma` is the input that found
the `p@oa,` normalisation bug.

`fuzz_smartwaiver_responses.py` feeds JSON documents to the Smartwaiver response parsers
(`smartwaiver_client.py`); the first byte picks the waiver list or the single-waiver parser.
Oracles: anything other than a well-formed response raises `SmartwaiverError` (nothing else),
and every waiver id that comes out matches the id alphabet, since ids go into a URL path.
Seeds are in `corpus/smartwaiver_responses/`.

Run locally: `PYTHONPATH=. python fuzz/fuzz_waiver_matching.py fuzz/corpus/waiver_matching -max_total_time=60`
(likewise for `smartwaiver_responses`). CI (`.github/workflows/fuzz.yml`) runs each 60 s on PRs and pushes to `master`, 10 minutes daily,
and on demand.
