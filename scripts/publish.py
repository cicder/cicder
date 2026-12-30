"""Publish through protected GitHub PRs. SPDX-License-Identifier: MIT."""

import argparse
import base64
from datetime import datetime, timezone
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from registry import Invalid, allocate, changes, encode, git, tree_records, validate


class GitHubError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(f"GitHub HTTP {status}: {message}")
        self.status = status


class GitHub:
    def __init__(self, repository, token):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository):
            raise Invalid("invalid repository")
        self.repository = repository
        self.token = token

    def request(self, path="", method="GET", body=None, query=None, missing=False):
        url = f"https://api.github.com/repos/{self.repository}{path}"
        if query:
            url += "?" + urlencode(query)
        request = Request(url, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        }, data=None if body is None else json.dumps(body).encode())
        try:
            with urlopen(request, timeout=30) as response:
                data = response.read()
                return json.loads(data) if data else None
        except HTTPError as error:
            if missing and error.code == 404:
                return None
            try:
                message = json.loads(error.read()).get("message", error.reason)
            except ValueError:
                message = error.reason
            raise GitHubError(error.code, message) from None

    def pages(self, path, **query):
        page = 1
        while True:
            batch = self.request(path, query=dict(query, per_page=100, page=page))
            yield from batch
            if len(batch) < 100:
                return
            page += 1

    def fetch(self, ref):
        credential = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
        env = dict(os.environ, GIT_CONFIG_COUNT="1",
                   GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                   GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {credential}")
        subprocess.run(["git", "fetch", "--no-tags",
                        f"https://github.com/{self.repository}.git", ref],
                       check=True, env=env)
        return git("rev-parse", "FETCH_HEAD").decode().strip()


def utc_date():
    return datetime.now(timezone.utc).date()


def authorize(protection, app_slug):
    rules = protection.get("required_pull_request_reviews") or {}
    restrictions = protection.get("restrictions") or {}
    checks = protection.get("required_status_checks") or {}
    check = {"context": "Registry merge gate", "app_id": 15368}
    if not (
        protection.get("enforce_admins", {}).get("enabled")
        and restrictions.get("users") == [] and restrictions.get("teams") == []
        and [app["slug"] for app in restrictions.get("apps", [])] == [app_slug]
        and not rules.get("bypass_pull_request_allowances", {}).get("apps")
        and not rules.get("bypass_pull_request_allowances", {}).get("users")
        and not rules.get("bypass_pull_request_allowances", {}).get("teams")
        and rules.get("require_code_owner_reviews")
        and rules.get("dismiss_stale_reviews")
        and rules.get("require_last_push_approval")
        and rules.get("required_approving_review_count", 0) >= 1
        and checks.get("strict") and check in checks.get("checks", [])
        and protection.get("allow_force_pushes", {}).get("enabled") is False
        and protection.get("allow_deletions", {}).get("enabled") is False
    ):
        raise Invalid("required main branch protection is missing or weaker than expected")


def review(api, pr, head, editors):
    decisions = {}
    for item in api.pages(f"/pulls/{pr['number']}/reviews"):
        user = item.get("user")
        if user and item["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            decisions[user["login"].casefold()] = item
    if any(item["state"] == "CHANGES_REQUESTED" for name, item in decisions.items()
           if name in editors):
        return None
    author = pr["user"]["login"].casefold()
    return next((item for name, item in sorted(decisions.items())
                 if name != author and name in editors and item["state"] == "APPROVED"
                 and item["commit_id"] == head), None)


def source_changes(base, head):
    fork_point = git("merge-base", base, head).decode().strip()
    previous = tree_records(fork_point)
    proposed = tree_records(head)
    paths = changes(validate(previous, "snapshot"), validate(proposed, "proposal"), "proposal")
    changed_files = git("diff", "--name-only", "--no-renames", "-z", fork_point, head).split(b"\0")
    if not paths or {path.encode() for path in paths} != set(changed_files) - {b""}:
        raise Invalid("a submission may only add pending exposure JSON files")
    return {path: proposed[path] for path in paths}


def require_proposal_ci(api, source, head):
    runs = api.request("/actions/workflows/validate.yml/runs", query={
        "event": "pull_request", "head_sha": head, "per_page": 100
    })["workflow_runs"]
    for run in runs:
        if (run["head_sha"] != head or not run["head_repository"]
                or run["head_repository"]["id"] != source["head"]["repo"]["id"]):
            continue
        jobs = api.request(f"/actions/runs/{run['id']}/jobs")["jobs"]
        if any(job["name"] == "Check registry proposal" and job["conclusion"] == "success"
               for job in jobs):
            return
    raise Invalid("the exact source commit needs a successful proposal CI check")


def source_authorization(api, source, head, editors, actor, run_id):
    """Bind the editorial decision to the exact source SHA supplied at dispatch."""
    if len(editors) == 1:
        if actor.casefold() not in editors or not re.fullmatch(r"[1-9][0-9]*", run_id):
            raise Invalid("single-editor publication requires an authorized GitHub dispatch")
        return {
            "id": run_id, "by": actor,
            "url": f"https://github.com/{api.repository}/actions/runs/{run_id}",
        }

    approved = review(api, source, head, editors)
    if not approved:
        raise Invalid("an authorized editor must approve this exact source commit")
    return {
        "id": str(approved["id"]), "by": approved["user"]["login"],
        "url": f"https://github.com/{api.repository}/pull/{source['number']}#pullrequestreview-{approved['id']}",
    }


def finalization(api, base, source, head, pending, authorization, day):
    number = source["number"]
    authorization_id = authorization["id"]
    branch = f"publication/{number}/{base}/{head}/{day}/{authorization_id}"
    web = f"https://github.com/{api.repository}"
    provenance = {
        "submission": f"{web}/pull/{number}",
        "submission_commit": head,
        "approved_by": authorization["by"],
        "review_url": authorization["url"],
        "finalization": f"{web}/tree/{branch}",
    }
    raw = tree_records(base)
    before = validate(raw, "snapshot")
    parsed = validate(raw | pending, "proposal")
    additions = allocate(before, {path: parsed[path] for path in pending}, day, provenance)
    files = {path: encode(value) for path, value in additions.items()}
    changes(before, validate(raw | files, "publication"), "publication")

    ref = api.request(f"/git/ref/heads/{branch}", missing=True)
    if ref is None:
        tree = api.request("/git/trees", "POST", {
            "base_tree": api.request(f"/git/commits/{base}")["tree"]["sha"],
            "tree": [{"path": path, "mode": "100644", "type": "blob", "content": data.decode()}
                     for path, data in files.items()],
        })
        user = source["user"]
        login = user["login"]
        if not re.fullmatch(r"[A-Za-z0-9-]+(?:\[bot\])?", login):
            raise Invalid("unexpected source login")
        commit = api.request("/git/commits", "POST", {
            "message": f"Publish CICDER contribution #{number}\n\n"
                       f"Source: {web}/pull/{number}/commits/{head}\n\n"
                       f"Co-authored-by: {login} <{user['id']}+{login}@users.noreply.github.com>",
            "tree": tree["sha"], "parents": [base],
        })
        ref = api.request("/git/refs", "POST", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    final = ref["object"]["sha"]
    if api.fetch(f"refs/heads/{branch}") != final:
        raise Invalid("finalization branch changed")
    if (git("rev-list", "--parents", "-n", "1", final).decode().split() != [final, base]
            or tree_records(final) != raw | files
            or set(git("diff", "--name-only", "-z", base, final).split(b"\0")) - {b""}
            != {path.encode() for path in files}):
        raise Invalid("existing finalization does not match the authorized allocation")
    prs = list(api.pages("/pulls", state="all", head=f"{api.repository.split('/')[0]}:{branch}", base="main"))
    if not prs:
        prs = [api.request("/pulls", "POST", {
            "base": "main", "head": branch, "title": f"Publish CICDER contribution #{number}",
            "body": (f"Finalizes contribution #{number} at `{head}`. "
                     f"Editorial authorization by @{provenance['approved_by']}: {provenance['review_url']}.\n\n"
                     "Review the generated records and approve this exact commit."),
        })]
    pr, = prs
    if pr["state"] != "open" or pr["head"]["sha"] != final:
        raise Invalid("finalization PR is closed or does not match its verified commit")
    print(f"Finalization PR #{pr['number']} at {final}. Allocated {', '.join(additions)}", flush=True)
    return pr, final


def main_head(api):
    return api.request("/git/ref/heads/main")["object"]["sha"]


def wait_and_merge(api, pr, head, base, editors, timeout, guard):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        latest = api.request(f"/pulls/{pr['number']}")
        if latest["merged"] and latest["head"]["sha"] == head:
            print(f"PR #{pr['number']} already merged as {latest['merge_commit_sha']}")
            return
        if main_head(api) != base:
            raise Invalid("main advanced; dispatch again to revalidate against current main")
        if latest["state"] != "open" or latest["head"]["sha"] != head:
            raise Invalid("PR closed or changed during publication")
        guard()
        approval = review(api, latest, head, editors)
        if approval and latest["mergeable_state"] == "clean":
            try:
                merged = api.request(f"/pulls/{pr['number']}/merge", "PUT",
                                     {"sha": head, "merge_method": "merge"})
            except GitHubError as error:
                if error.status not in {405, 409}:
                    raise
            else:
                if merged["merged"]:
                    print(f"PR #{pr['number']} merged as {merged['sha']} with review {approval['id']}")
                    return
        time.sleep(15)
    raise Invalid("merge window expired; dispatch again after the required checks and review")


def publish(api, args, editors, app_slug):
    if api.request()["default_branch"] != "main":
        raise Invalid("expected main as the default branch")
    authorize(api.request("/branches/main/protection"), app_slug)
    base = api.fetch("refs/heads/main")
    path = f"/pulls/{args.pr}"
    source = api.request(path)
    if source["base"]["ref"] != "main" or source["head"]["sha"] != args.head:
        raise Invalid("wrong base or source SHA")
    if source["merged"] and args.kind == "maintenance":
        print(f"Maintenance PR #{args.pr} already merged")
        return
    raw = tree_records(base)
    before = validate(raw, "snapshot")
    if args.kind == "submission":
        url = f"https://github.com/{api.repository}{path.replace('/pulls/', '/pull/')}"
        prior = [record["provenance"] for record in before.values()
                 if record["provenance"]["submission"] == url]
        if prior:
            if any(item["submission_commit"] != args.head for item in prior):
                raise Invalid("a different revision of this contribution was already published")
            print(f"Contribution #{args.pr} at {args.head} already published")
            return
    if base != os.environ["GITHUB_SHA"]:
        raise Invalid("trusted workflow checkout is stale; dispatch from current main")
    if source["state"] != "open" or source["draft"]:
        raise Invalid("expected an open, ready pull request")
    if api.fetch(f"refs/pull/{args.pr}/head") != args.head:
        raise Invalid("source changed during fetch")
    if args.kind == "maintenance":
        if git("merge-base", base, args.head).decode().strip() != base:
            raise Invalid("maintenance PR must include current main")
        changes(before, validate(tree_records(args.head), "maintenance"), "maintenance")
        wait_and_merge(api, source, args.head, base, editors, args.wait, lambda: None)
        return

    actor = os.environ["GITHUB_ACTOR"]
    run_id = os.environ["GITHUB_RUN_ID"]
    authorization = source_authorization(api, source, args.head, editors, actor, run_id)
    print(f"Source PR #{args.pr} at {args.head} authorized by {authorization['by']} "
          f"via {authorization['url']}", flush=True)
    require_proposal_ci(api, source, args.head)
    pending = source_changes(base, args.head)
    day = utc_date()
    pr, final = finalization(api, base, source, args.head, pending, authorization, day)
    if pr["user"]["login"] != f"{app_slug}[bot]":
        raise Invalid("finalization PR was not opened by the registry app")

    def guard():
        latest = api.request(path)
        if (utc_date() != day or latest["state"] != "open" or latest["draft"]
                or latest["base"]["ref"] != "main" or latest["head"]["sha"] != args.head):
            raise Invalid("publication date or source PR changed; redispatch")
        if source_authorization(api, latest, args.head, editors, actor, run_id) != authorization:
            raise Invalid("original editorial authorization changed; redispatch")

    wait_and_merge(api, pr, final, base, editors, args.wait, guard)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--head", required=True)
    parser.add_argument("--kind", choices=["submission", "maintenance"], required=True)
    parser.add_argument("--wait", type=int, default=2400)
    args = parser.parse_args()
    editors = set(os.environ["CICDER_EDITORS"].lower().split())
    if (args.pr < 1 or not re.fullmatch(r"[0-9a-f]{40}", args.head)
            or not {os.environ["GITHUB_ACTOR"].lower(), os.environ["TRIGGERING_ACTOR"].lower()} <= editors):
        parser.exit(1, "Invalid request or actor outside the publication allowlist\n")
    try:
        publish(GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"]), args,
                editors, os.environ["APP_SLUG"])
    except (Invalid, GitHubError) as error:
        parser.exit(1, f"Publication stopped: {error}\n")


if __name__ == "__main__":
    main()
