"""Exercise the publisher on synthetic Git objects and a simulated GitHub. MIT."""

from datetime import date
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_registry import FIRST, proposed

from publish import publish, source_authorization
from registry import Invalid, encode, git, tree_records, validate


class SimulatedGitHub:
    repository = "example/registry"

    def __init__(self, base, head, root):
        self.base = base
        self.head = head
        self.root = root
        self.refs = {}
        self.final = None
        self.final_review = False
        self.merges = 0

    def fetch(self, ref):
        if ref == "refs/heads/main":
            return self.base
        if ref == "refs/pull/1/head":
            return self.head
        return self.refs[ref]

    def pages(self, path, **query):
        if path == "/pulls":
            return iter([self.final] if self.final else [])
        if path == "/pulls/2/reviews" and self.final_review:
            return iter([{
                "id": 3, "user": {"login": "editor"}, "state": "APPROVED",
                "commit_id": self.final["head"]["sha"],
            }])
        if path == "/pulls/1/reviews":
            return iter([])
        return iter([])

    def request(self, path="", method="GET", body=None, query=None, missing=False):
        if not path:
            return {"default_branch": "main"}
        if path == "/branches/main/protection":
            enabled = {"enabled": True}
            disabled = {"enabled": False}
            return {
                "enforce_admins": enabled, "allow_force_pushes": disabled, "allow_deletions": disabled,
                "restrictions": {"users": [], "teams": [], "apps": [{"slug": "publisher"}]},
                "required_pull_request_reviews": {
                    "require_code_owner_reviews": True, "dismiss_stale_reviews": True,
                    "require_last_push_approval": True, "required_approving_review_count": 1,
                },
                "required_status_checks": {
                    "strict": True, "checks": [{"context": "Registry merge gate", "app_id": 15368}],
                },
            }
        if path == "/pulls/1":
            return {
                "number": 1, "user": {"login": "editor", "id": 11},
                "head": {"sha": self.head, "repo": {"id": 10}},
                "base": {"ref": "main"}, "state": "open", "draft": False, "merged": False,
            }
        if path == "/actions/workflows/validate.yml/runs":
            return {"workflow_runs": [{"id": 31, "head_sha": self.head, "head_repository": {"id": 10}}]}
        if path == "/actions/runs/31/jobs":
            return {"jobs": [{"name": "Check registry proposal", "conclusion": "success"}]}
        if path == "/git/ref/heads/main":
            return {"object": {"sha": self.base}}
        if path.startswith("/git/ref/heads/publication/"):
            sha = self.refs.get("refs/heads/" + path.removeprefix("/git/ref/heads/"))
            return {"object": {"sha": sha}} if sha else None
        if path == f"/git/commits/{self.base}":
            return {"tree": {"sha": git("rev-parse", f"{self.base}^{{tree}}").decode().strip()}}
        if path == "/git/trees" and method == "POST":
            git("read-tree", body["base_tree"])
            for item in body["tree"]:
                file = self.root / item["path"]
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(item["content"])
                git("add", item["path"])
            return {"sha": git("write-tree").decode().strip()}
        if path == "/git/commits" and method == "POST":
            return {"sha": git("commit-tree", body["tree"], "-p", body["parents"][0],
                               "-m", body["message"]).decode().strip()}
        if path == "/git/refs" and method == "POST":
            assert body["ref"] not in self.refs
            self.refs[body["ref"]] = body["sha"]
            return {"object": {"sha": body["sha"]}}
        if path == "/pulls" and method == "POST":
            final_sha = self.refs["refs/heads/" + body["head"]]
            validate(tree_records(final_sha), "publication")
            self.final = {
                "number": 2, "user": {"login": "publisher[bot]"}, "head": {"sha": final_sha},
                "state": "open", "merged": False, "mergeable_state": "clean",
            }
            return self.final
        if path == "/pulls/2":
            return self.final
        if path == "/pulls/2/merge" and method == "PUT":
            assert self.final_review and body["sha"] == self.final["head"]["sha"]
            assert git("rev-parse", f"{body['sha']}^").decode().strip() == self.base
            self.base = body["sha"]
            self.final.update(state="closed", merged=True, merge_commit_sha=self.base)
            self.merges += 1
            return {"merged": True, "sha": self.base}
        raise AssertionError((path, method, query))


class PublicationIntegrationTests(unittest.TestCase):
    def test_single_editor_retries_then_merges_one_synthetic_record(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            schema = root / "schema" / "exposure.schema.json"
            schema.parent.mkdir()
            original = Path(__file__).resolve().parents[1] / "schema" / schema.name
            schema.write_bytes(original.read_bytes())
            with patch("registry.ROOT", root), patch("sys.stdout", new_callable=io.StringIO):
                git("init", "--quiet")
                git("config", "user.name", "Registry test")
                git("config", "user.email", "test@example.org")
                git("add", "schema")
                git("commit", "--quiet", "-m", "Initialize synthetic repository")
                base = git("rev-parse", "HEAD").decode().strip()
                proposal = root / FIRST
                proposal.parent.mkdir(parents=True)
                proposal.write_bytes(encode(proposed()))
                git("add", FIRST)
                git("commit", "--quiet", "-m", "Propose synthetic record")
                head = git("rev-parse", "HEAD").decode().strip()
                api = SimulatedGitHub(base, head, root)
                args = SimpleNamespace(pr=1, head=head, kind="submission", wait=1)
                with patch.dict(os.environ, GITHUB_SHA=base, GITHUB_ACTOR="editor", GITHUB_RUN_ID="37"), \
                        patch("publish.utc_date", return_value=date(2026, 12, 31)):
                    with patch("publish.time.monotonic", side_effect=[0, 0, 2]), \
                            patch("publish.time.sleep") as waited:
                        with self.assertRaisesRegex(Invalid, "merge window expired"):
                            publish(api, args, {"editor"}, "publisher")
                        waited.assert_called_once()
                    self.assertEqual(api.merges, 0)
                    self.assertEqual(tree_records(api.base), {})
                    self.assertEqual(len(api.refs), 1)
                    final_head = api.final["head"]["sha"]
                    args.wait = 10
                    api.final_review = True
                    publish(api, args, {"editor"}, "publisher")
                    self.assertEqual(api.base, final_head)
                    publish(api, args, {"editor"}, "publisher")
                    self.assertEqual(api.merges, 1)
                records = validate(tree_records(api.base), "snapshot")
                record, = records.values()
                self.assertEqual(record["id"], "CICDER-2026-0001")
                self.assertEqual(record["provenance"]["submission_commit"], head)
                self.assertEqual(record["provenance"]["review_url"],
                                 "https://github.com/example/registry/actions/runs/37")

    def test_source_authorization_rejects_other_actors_and_multi_editor_without_review(self):
        api = SimulatedGitHub("base", "head", Path("."))
        source = api.request("/pulls/1")
        with self.assertRaisesRegex(Invalid, "authorized GitHub dispatch"):
            source_authorization(api, source, "head", {"editor"}, "other", "37")
        with self.assertRaisesRegex(Invalid, "approve this exact source commit"):
            source_authorization(api, source, "head", {"editor", "other"}, "editor", "37")
