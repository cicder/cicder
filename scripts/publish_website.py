"""Reconcile the static website with canonical main. SPDX-License-Identifier: MIT."""

from hashlib import sha256
import json
import os
import re
import subprocess
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


METADATA = "https://cicder.org/api/v1/metadata.json"
DISPATCH = "https://api.github.com/repos/cicder/website/actions/workflows/publish.yml/dispatches"
PUBLIC_PATHS = (
    "exposures", "schema", "policies", "CONTRIBUTING.md", "GOVERNANCE.md",
    "SECURITY.md", "LICENSE",
)


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


HTTP = build_opener(NoRedirects())


def git(*args):
    return subprocess.check_output(["git", *args])


def fingerprint(revision):
    return sha256(git("ls-tree", "-r", "-z", revision, "--", *PUBLIC_PATHS)).hexdigest()


def latest():
    git("fetch", "--quiet", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main")
    return git("rev-parse", "refs/remotes/origin/main").decode().strip()


def metadata():
    try:
        request = Request(METADATA, headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": "CICDER-Publisher/1.0",
        })
        with HTTP.open(request, timeout=15) as reply:
            details = json.load(reply)
            return details if isinstance(details, dict) else {}
    except (URLError, ValueError, TimeoutError):
        return {}


def matches(details, head, digest):
    revision = details.get("canonical_commit")
    if details.get("canonical_content_digest") != digest or not isinstance(revision, str):
        return False
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        return False
    known = subprocess.run(
        ["git", "merge-base", "--is-ancestor", revision, head],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    ).returncode == 0
    return known and fingerprint(revision) == digest


def request_deployment(token, forced):
    request = Request(
        DISPATCH,
        method="POST",
        data=json.dumps({"ref": "main", "inputs": {"force": str(forced).lower()}}).encode(),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with HTTP.open(request, timeout=30) as reply:
            print(f"Website workflow dispatch accepted (HTTP {reply.status})", flush=True)
    except HTTPError as error:
        raise SystemExit(f"Website workflow dispatch failed with HTTP {error.code}") from None
    except (URLError, TimeoutError) as error:
        raise SystemExit(f"Website workflow dispatch failed ({type(error).__name__})") from None


def main():
    head = latest()
    digest = fingerprint(head)
    previous = metadata()
    forced = os.environ.get("CICDER_FORCE_REBUILD", "").lower() == "true"
    if matches(previous, head, digest) and not forced:
        print(f"Public content already matches canonical main ({head})")
        return
    token = os.environ.get("CICDER_WEBSITE_DISPATCH_TOKEN")
    if not token:
        message = "CICDER_WEBSITE_DISPATCH_TOKEN is unset. Website reconciliation runs independently."
        if forced:
            raise SystemExit(message)
        print(f"::notice::{message}")
        return
    print(f"Requesting production publication of public content at {head}", flush=True)
    request_deployment(token, forced)

    deadline = monotonic() + 24 * 60
    while monotonic() < deadline:
        sleep(15)
        deployed = metadata()
        head = latest()
        digest = fingerprint(head)
        old_deployment = previous.get("publication_id")
        new_deployment = deployed.get("publication_id")
        advanced = not forced or (new_deployment and new_deployment != old_deployment)
        if advanced and matches(deployed, head, digest):
            print(f"Verified public deployment of canonical revision {deployed['canonical_commit']} in website publication {new_deployment}")
            return
    raise SystemExit("Production metadata did not converge. Inspect the website Actions run and rerun reconciliation.")


if __name__ == "__main__":
    main()
