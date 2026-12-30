"""Validate GitHub event trees with read-only permissions. SPDX-License-Identifier: MIT."""

import json
import os
import re
import sys
from pathlib import Path

from registry import Invalid, changes, git, tree_records, validate


def main():
    job = sys.argv[1]
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    kind = os.environ["GITHUB_EVENT_NAME"]
    head = os.environ["GITHUB_SHA"]
    raw = tree_records(head)
    if kind == "push":
        validate(raw, "snapshot")
        return
    if kind == "pull_request":
        pr = event["pull_request"]
        base = git("rev-parse", f"{head}^1").decode().strip()
        before = validate(tree_records(base), "snapshot")
        if job == "proposal":
            after = validate(raw, "proposal")
            if any(record["status"] == "pending" for record in after.values()):
                changes(before, after, "proposal")
            return
        app_slug = os.environ.get("APP_SLUG")
        bot_branch = (app_slug and pr["user"]["login"] == f"{app_slug}[bot]"
                      and pr["head"]["repo"]["full_name"] == os.environ["GITHUB_REPOSITORY"]
                      and re.fullmatch(r"publication/\d+/[a-f0-9]{40}/[a-f0-9]{40}/\d{4}-\d{2}-\d{2}/\d+",
                                       pr["head"]["ref"]))
        mode = "publication" if bot_branch else "maintenance"
    elif kind == "merge_group":
        base = event["merge_group"]["base_sha"]
        before = validate(tree_records(base), "snapshot")
        mode = "publication" if raw.keys() - before.keys() else "maintenance"
    else:
        raise Invalid("unsupported validation event")
    changes(before, validate(raw, mode), mode)


if __name__ == "__main__":
    try:
        main()
    except Invalid as error:
        sys.exit(f"Registry validation failed: {error}")
