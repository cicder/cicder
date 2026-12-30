"""Synthetic registry fixtures only. SPDX-License-Identifier: MIT."""

from copy import deepcopy
from datetime import date
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from publish import GitHubError, authorize, review, source_changes, wait_and_merge
from registry import Invalid, allocate, changes, decode, encode, git, tree_records, validate
from release import snapshot_tag


FIRST = "exposures/2026/CICDER-PENDING-00000000-0000-4000-8000-000000000001.json"
SECOND = FIRST.replace("000001.json", "000002.json")
DAY = date(2026, 12, 31)
PROVENANCE = {
    "submission": "https://example.org/pull/1",
    "submission_commit": "a" * 40,
    "approved_by": "editor",
    "review_url": "https://example.org/pull/1#review",
    "finalization": "https://example.org/tree/publication",
}


def proposed(summary="Synthetic fixture"):
    return {
        "schema_version": "1.0.0", "id": "CICDER-PENDING", "status": "pending",
        "summary": summary, "description": "A test record with no real exposure.",
        "credits": [{"name": "Test contributor", "type": "organization", "role": "verification"}],
        "validation": {"status": "verified", "methodology": "Fixture", "evidence_summary": "Fixture"},
        "affected": [{"component": "Synthetic workflow"}],
        "categories": ["pipeline-execution"], "security_boundaries": ["Synthetic scope"],
        "severity": {"rating": "unknown"}, "impact": "Test coverage",
        "remediation": {"status": "unknown", "description": "Fixture"},
        "references": [{"type": "evidence", "url": "https://example.org/evidence"}],
        "timeline": [{"date": "2026-01-01", "event": "Synthetic observation"}],
    }


def serialized(records):
    return {path: encode(value) for path, value in records.items()}


def first_publication():
    return allocate({}, {FIRST: proposed()}, DAY, PROVENANCE)


class RegistryTests(unittest.TestCase):
    def test_baseline_schema_and_round_trip(self):
        proposal = {FIRST: proposed()}
        self.assertEqual(validate(serialized(proposal), "proposal"), proposal)
        published = first_publication()
        self.assertEqual(validate(serialized(published), "snapshot"), published)
        self.assertEqual(changes({}, published, "publication"), list(published))

    def test_invalid_records(self):
        for updates in (
            {"schema_version": "2.0.0"}, {"id": "CICDER-2026-0000"}, {"credits": []},
            {"description": "![report](https://example.org/image.png)"},
            {"description": "data:image/png;base64,abc"}, {"description": "A" * 150},
            {"timeline": [{"date": "2026-02-30", "event": "Invalid"}]},
            {"classifications": {"cwe": ["CWE-0"], "owasp_cicd": ["CICD-SEC-11"]}},
            {"severity": {"rating": "urgent"}}, {"severity": {"rating": "high", "cvss_score": 8}},
            {"references": [{"type": "evidence", "url": "https://user:pass@example.org/"}]},
            {"aliases": ["GHSA-123"]}, {"related_ids": ["CICDER-2026-9000"]},
            {"published_date": "2026-01-01"}, {"provenance": PROVENANCE},
        ):
            with self.subTest(updates=updates), self.assertRaises(Invalid):
                validate(serialized({FIRST: proposed() | updates}), "proposal")

    def test_duplicate_keys_and_invalid_json_values(self):
        for raw in (b'{"id": 1, "id": 2}', b'{"value": NaN}'):
            with self.subTest(raw=raw), self.assertRaises(Invalid):
                decode(raw)

    def test_duplicate_alias_summary_and_id(self):
        for other in (proposed(), proposed("Different") | {"aliases": ["CVE-2026-0001"]}):
            initial = proposed() | {"aliases": ["CVE-2026-0001"]}
            with self.assertRaises(Invalid):
                validate(serialized({FIRST: initial, SECOND: other}), "proposal")
        published = first_publication()
        path, record = next(iter(published.items()))
        with self.assertRaises(Invalid):
            validate(serialized(published | {path.replace("0001", "0002"): record}), "snapshot")

    def test_pending_never_passes_merge_or_snapshot(self):
        for mode in ("publication", "maintenance", "snapshot"):
            with self.subTest(mode=mode), self.assertRaisesRegex(Invalid, "placeholder"):
                validate(serialized({FIRST: proposed()}), mode)

    def test_attachment_and_wrong_year_rejected(self):
        for path in ("exposures/2026/report.png", FIRST.replace("2026", "2025")):
            with self.subTest(path=path), self.assertRaises(Invalid):
                validate(serialized({path: proposed()}), "proposal")
        path, record = next(iter(first_publication().items()))
        with self.assertRaises(Invalid):
            validate(serialized({path.replace("2026/", "2027/"): record}), "snapshot")

    def test_publication_requires_verification(self):
        record = proposed()
        record["validation"]["status"] = "potential"
        validate(serialized({FIRST: record}), "proposal")
        with self.assertRaises(Invalid):
            validate(serialized(allocate({}, {FIRST: record}, DAY, PROVENANCE)), "snapshot")

    def test_concurrent_proposals_recompute_against_updated_registry(self):
        first = first_publication()
        stale = allocate({}, {SECOND: proposed("Other")}, DAY, PROVENANCE)
        self.assertEqual(first.keys(), stale.keys())
        with self.assertRaises(Invalid):
            changes(first, stale, "publication")
        fresh = allocate(first, {SECOND: proposed("Other")}, DAY, PROVENANCE)
        self.assertTrue(next(iter(fresh)).endswith("0002.json"))
        validate(serialized(first | fresh), "snapshot")

    def test_deterministic_batch_and_retry(self):
        batch = {SECOND: proposed("Second"), FIRST: proposed("First")}
        result = allocate({}, batch, DAY, PROVENANCE)
        self.assertEqual(result, allocate({}, dict(reversed(list(batch.items()))), DAY, PROVENANCE))
        self.assertEqual(next(iter(result.values()))["summary"], "First")

    def test_year_rollover_and_sequence_expansion(self):
        old = first_publication()
        path, record = next(iter(old.items()))
        expanded = {path.replace("0001", "9999"): record | {"id": "CICDER-2026-9999"}}
        self.assertTrue(next(iter(allocate(expanded, {SECOND: proposed()}, DAY, PROVENANCE))).endswith("10000.json"))
        self.assertTrue(next(iter(allocate(old, {SECOND: proposed()}, date(2027, 1, 1), PROVENANCE))).endswith("2027-0001.json"))

    def test_correction_withdrawal_and_preservation(self):
        old = first_publication()
        path, original = next(iter(old.items()))
        changed = deepcopy(original)
        changed.update(status="withdrawn", withdrawal={"date": DAY.isoformat(), "reason": "Synthetic"},
                       corrections=[{"date": DAY.isoformat(), "description": "Withdraw test"}])
        withdrawal = {path: changed}
        validate(serialized(withdrawal), "snapshot")
        changes(old, withdrawal, "maintenance")
        for before, after in ((old, {}), (old, {path.replace("0001", "0002"): original}),
                              (withdrawal, old), ({}, old),
                              (old, {path: original | {"summary": "Undocumented correction"}})):
            with self.subTest(before=before.keys(), after=after.keys()), self.assertRaises(Invalid):
                changes(before, after, "maintenance")


    def test_git_proposal_reads_only_added_regular_json(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            schema = root / "schema" / "exposure.schema.json"
            schema.parent.mkdir()
            original_schema = Path(__file__).resolve().parents[1] / "schema" / schema.name
            schema.write_bytes(original_schema.read_bytes())
            with patch("registry.ROOT", root):
                git("init", "--quiet")
                git("config", "user.name", "Registry test")
                git("config", "user.email", "test@example.org")
                git("add", "schema")
                git("commit", "--quiet", "-m", "Initialize synthetic repository")
                base = git("rev-parse", "HEAD").decode().strip()
                proposal = root / FIRST
                proposal.parent.mkdir(parents=True)
                proposal.write_bytes(encode(proposed()))
                git("add", "exposures")
                git("commit", "--quiet", "-m", "Add synthetic proposal")
                self.assertEqual(source_changes(base, "HEAD"), {FIRST: proposal.read_bytes()})
                script = root / "unrelated.sh"
                script.write_text("exit 1\n")
                git("add", script.name)
                git("commit", "--quiet", "-m", "Add unrelated change")
                with self.assertRaisesRegex(Invalid, "only add pending"):
                    source_changes(base, "HEAD")
                proposal.unlink()
                proposal.symlink_to(script)
                git("add", FIRST)
                git("commit", "--quiet", "-m", "Replace proposal with symlink")
                with self.assertRaisesRegex(Invalid, "regular non-executable"):
                    tree_records("HEAD")

    def test_snapshot_names_do_not_replace_existing_tags(self):
        self.assertEqual(snapshot_tag([], DAY), "registry/2026-12-31")
        self.assertEqual(snapshot_tag(["registry/2026-12-31", "registry/2026-12-31.2"], DAY),
                         "registry/2026-12-31.3")


class FakeGitHub:
    def __init__(self):
        self.base = "base"
        self.head = "reviewed"
        self.merged = False
        self.merge_attempts = []
        self.failure = None

    def request(self, path, method="GET", body=None):
        if path.startswith("/git/ref"):
            return {"object": {"sha": self.base}}
        if method == "PUT":
            self.merge_attempts.append(body)
            if self.failure:
                failure, self.failure = self.failure, None
                raise failure
            self.merged = True
            return {"merged": True, "sha": "merged"}
        return {"number": 12, "state": "open", "head": {"sha": self.head}, "merged": self.merged,
                "mergeable_state": "clean", "user": {"login": "contributor"},
                "merge_commit_sha": "merged"}

    def pages(self, path):
        return iter([{"id": 1, "user": {"login": "editor"}, "state": "APPROVED",
                      "commit_id": "reviewed"}])


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeGitHub()
        self.pr = {"number": 12, "user": {"login": "contributor"}}
        self.enterContext(patch("publish.time.sleep"))
        self.enterContext(patch("sys.stdout", new_callable=io.StringIO))

    def merge(self):
        wait_and_merge(self.api, self.pr, "reviewed", "base", {"editor"}, 60, lambda: None)

    def test_only_exact_allowlisted_review_counts(self):
        self.assertIsNone(review(self.api, self.pr, "unreviewed", {"editor"}))
        self.assertIsNone(review(self.api, self.pr, "reviewed", {"someone-else"}))
        self.assertIsNotNone(review(self.api, self.pr, "reviewed", {"editor"}))

    def test_optional_protection_cannot_silently_allow_publication(self):
        with self.assertRaises(Invalid):
            authorize({}, "registry-app")

    def test_stale_base_and_head_fail_without_merge(self):
        self.api.base = "advanced"
        with self.assertRaisesRegex(Invalid, "main advanced"):
            self.merge()
        self.api.base = "base"
        self.api.head = "moved"
        with self.assertRaisesRegex(Invalid, "changed"):
            self.merge()
        self.assertEqual(self.api.merge_attempts, [])

    def test_rejected_then_successful_merge_uses_same_head(self):
        self.api.failure = GitHubError(405, "checks pending")
        self.merge()
        self.assertEqual(self.api.merge_attempts, [{"sha": "reviewed", "merge_method": "merge"}] * 2)

    def test_interruption_can_resume_and_merged_retry_is_noop(self):
        self.api.failure = TimeoutError("interrupted")
        with self.assertRaises(TimeoutError):
            self.merge()
        self.merge()
        self.api.base = "already advanced"
        self.merge()
        self.assertEqual(len(self.api.merge_attempts), 2)

    def test_source_guard_prevents_publication(self):
        def changed_source():
            raise Invalid("source changed")

        with self.assertRaisesRegex(Invalid, "source changed"):
            wait_and_merge(self.api, self.pr, "reviewed", "base", {"editor"}, 60, changed_source)
        self.assertFalse(self.api.merge_attempts)
