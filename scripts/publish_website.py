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
        with HTTP.open(Request(METADATA, headers={"Cache-Control": "no-cache"}), timeout=15) as reply:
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


def request_deployment():
    hook = os.environ.get("CICDER_PAGES_DEPLOY_HOOK", "")
    if not re.fullmatch(r"https://api\.cloudflare\.com/client/v4/pages/webhooks/deploy_hooks/[a-zA-Z0-9_-]+", hook):
        raise SystemExit("Set the CICDER_PAGES_DEPLOY_HOOK secret to the production Pages Deploy Hook")
    try:
        with HTTP.open(Request(hook, data=b"", method="POST"), timeout=30) as reply:
            response = json.load(reply)
    except HTTPError as error:
        raise SystemExit(f"Pages hook returned HTTP {error.code}; check the deployment log before retrying") from None
    except (URLError, ValueError, TimeoutError) as error:
        raise SystemExit(f"Pages hook request failed ({type(error).__name__}); check Pages before retrying") from None
    if not isinstance(response, dict) or not response.get("success"):
        raise SystemExit("Pages rejected the deploy hook. Check the Cloudflare deployment log.")
    result = response.get("result")
    deployment = result.get("id") if isinstance(result, dict) else None
    if not isinstance(deployment, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", deployment):
        raise SystemExit("Pages did not return a deployment request ID")
    print(f"Accepted Pages deployment request {deployment}", flush=True)


def main():
    head = latest()
    digest = fingerprint(head)
    previous = metadata()
    forced = os.environ.get("CICDER_FORCE_REBUILD", "").lower() == "true"
    if matches(previous, head, digest) and not forced:
        print(f"Public content already matches canonical main ({head})")
        return
    print(f"Requesting production publication of public content at {head}", flush=True)
    request_deployment()

    deadline = monotonic() + 24 * 60
    while monotonic() < deadline:
        sleep(15)
        deployed = metadata()
        head = latest()
        digest = fingerprint(head)
        old_deployment = previous.get("deployment_url")
        new_deployment = deployed.get("deployment_url")
        advanced = not forced or (new_deployment and new_deployment != old_deployment)
        if advanced and matches(deployed, head, digest):
            print(f"Verified public deployment of canonical revision {deployed['canonical_commit']} at {new_deployment}")
            return
    raise SystemExit("Production metadata did not converge. Inspect the Pages build log and rerun publication.")


if __name__ == "__main__":
    main()
