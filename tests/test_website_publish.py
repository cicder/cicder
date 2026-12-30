"""Website deployment reconciliation tests. SPDX-License-Identifier: MIT."""

import io
from contextlib import redirect_stdout
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import publish_website


class WebsitePublicationTests(unittest.TestCase):
    def setUp(self):
        self.head = "a" * 40
        self.digest = "b" * 64
        self.production = {
            "canonical_commit": self.head,
            "canonical_content_digest": self.digest,
            "publication_id": "123.1",
        }
        self.addCleanup(patch.stopall)
        self.enterContext(redirect_stdout(io.StringIO()))
        patch.object(publish_website, "latest", return_value=self.head).start()
        patch.object(publish_website, "fingerprint", return_value=self.digest).start()
        patch.object(publish_website.subprocess, "run", return_value=SimpleNamespace(returncode=0)).start()
        patch.object(publish_website, "sleep").start()
        patch.dict(publish_website.os.environ, {"CICDER_FORCE_REBUILD": "false", "CICDER_WEBSITE_DISPATCH_TOKEN": "fixture"}).start()

    def test_synchronized_production_does_not_dispatch(self):
        with patch.object(publish_website, "metadata", return_value=self.production), \
                patch.object(publish_website, "request_deployment") as hook:
            publish_website.main()
        hook.assert_not_called()

    def test_stale_production_dispatches_and_checks_metadata(self):
        with patch.object(publish_website, "metadata", side_effect=[{}, self.production]) as read, \
                patch.object(publish_website, "request_deployment") as hook:
            publish_website.main()
        hook.assert_called_once()
        self.assertEqual(read.call_count, 2)

    def test_manual_rebuild_waits_for_a_new_deployment(self):
        refreshed = {**self.production, "publication_id": "124.1"}
        with patch.dict(publish_website.os.environ, {"CICDER_FORCE_REBUILD": "true"}), \
                patch.object(publish_website, "metadata", side_effect=[self.production, self.production, refreshed]) as read, \
                patch.object(publish_website, "request_deployment") as hook:
            publish_website.main()
        hook.assert_called_once()
        self.assertEqual(read.call_count, 3)

    def test_failed_convergence_is_reported(self):
        with patch.object(publish_website, "monotonic", side_effect=[0, 1500]), \
                patch.object(publish_website, "metadata", return_value={}), \
                patch.object(publish_website, "request_deployment"):
            with self.assertRaisesRegex(SystemExit, "did not converge"):
                publish_website.main()

    def test_dispatch_failure_redacts_authentication(self):
        token = "test-fixture"
        error = HTTPError(publish_website.DISPATCH, 503, "failed", {}, None)
        with patch.object(publish_website.HTTP, "open", side_effect=error):
            with self.assertRaisesRegex(SystemExit, "HTTP 503") as failure:
                publish_website.request_deployment(token, False)
        self.assertNotIn(token, str(failure.exception))

    def test_scheduled_website_reconciliation_remains_available_without_dispatch_token(self):
        with patch.dict(publish_website.os.environ, {"CICDER_WEBSITE_DISPATCH_TOKEN": ""}), \
                patch.object(publish_website, "metadata", return_value={}), \
                patch.object(publish_website, "request_deployment") as dispatch:
            publish_website.main()
        dispatch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
