# Contributing

1. Check for an existing record about the same underlying exposure. Follow the [disclosure policy](policies/disclosure.md) before sharing any details.
2. Open a PR with one or more files named `exposures/YYYY/CICDER-PENDING-<uuid>.json`. Use the current UTC year for the submission directory and a different UUID for each file. Set `id` to `CICDER-PENDING`, `status` to `pending`, and `schema_version` to `1.0.0`. Keep publication and provenance fields for the allocator. Include the required fields in the [schema](schema/exposure.schema.json).
3. Document the affected scope, boundary, demonstrated impact, validation method, and public evidence. Link to evidence using HTTP(S). Keep images, screenshots, embedded media, binary attachments and credentials out of submissions. Add human or organizational attribution and credit tools when appropriate.
4. Run the following commands from the repository root with Python 3.11 or newer. Commit only the pending records in an exposure PR.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-deps -r requirements.txt
.venv/bin/python scripts/registry.py --base origin/main
.venv/bin/python -m unittest discover -s tests -v
```

Generate a filename UUID with `python3 -c 'import uuid; print(uuid.uuid4())'`. Use `--mode maintenance` when validating a correction PR. Fetch `origin/main` before comparing against it. Automated checks validate URL syntax locally. Reviewers assess the evidence and can account for temporarily unavailable sources.

An editor reviews the exact source commit and dispatches publication after the proposal check succeeds. With one editor, the authenticated dispatch records editorial acceptance, including when that editor submitted the source PR. With multiple editors, an editor other than the source PR author must leave an approving GitHub review of the exact source commit before dispatch. The publication App opens a separate PR for the finalized records, links the source PR and commit, and credits the contributor. An authorized editor reviews the finalized commit. The App merges it after the required checks pass. The original proposal can then be closed with a link to the published records.

To change an existing exposure, use a separate correction PR. Preserve the identifier and append a correction entry describing what changed. See the [corrections policy](policies/corrections.md).
