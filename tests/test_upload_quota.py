import json
import unittest
from contextlib import ExitStack, nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from googleapiclient.errors import HttpError
from httplib2 import Response

import youtube_upload
from cot_core.upload_core import is_quota_error
from cot_gui.upload_gui import UploadGui


def http_error(reason):
    content = json.dumps({"error": {"code": 403, "message": "Denied",
                                     "errors": [{"reason": reason}]}}).encode()
    return HttpError(Response({"status": "403"}), content)


class QuotaErrorTests(unittest.TestCase):
    def test_recognizes_only_daily_quota_and_upload_limits(self):
        for reason in ("quotaExceeded", "dailyLimitExceeded", "dailyLimitExceededUnreg", "uploadLimitExceeded"):
            with self.subTest(reason=reason):
                self.assertTrue(is_quota_error(http_error(reason)))
        self.assertFalse(is_quota_error(http_error("forbidden")))
        self.assertFalse(is_quota_error(ValueError("quotaExceeded")))
        self.assertFalse(is_quota_error(HttpError(Response({"status": "403"}), b"not json")))


class UploadQuotaTests(unittest.TestCase):
    def run_upload(self, *, can_upload=True, send_error=None, thumbnail_error=None, movie_count=1):
        movie = SimpleNamespace(row={"folder_name": "folder", "title": "title"},
                                thumbnail_sha256="hash", path="movie.mp4", movie_id="movie")
        review = SimpleNamespace(movies=[movie] * movie_count, channel_id="channel", configured_channel="channel",
                                 history_path="history")
        journal = MagicMock()
        journal.exclusive.return_value = nullcontext()
        journal.begin.return_value = "attempt123456"
        quota = MagicMock()
        quota.can_upload.return_value = can_upload
        with ExitStack() as stack:
            for name, value in {
                "_review_matches_configuration": MagicMock(),
                "_authenticated_channel": MagicMock(return_value=("channel", "channel")),
                "UploadJournal": MagicMock(return_value=journal),
                "QuotaTracker": MagicMock(return_value=quota),
                "verify_review_rows": MagicMock(),
                "load_upload_log": MagicMock(return_value={}),
                "staged_upload": MagicMock(return_value=nullcontext("data")),
                "staged_thumbnail": MagicMock(return_value=nullcontext("thumbnail")),
                "_upload_body": MagicMock(return_value={}),
                "_send_reviewed_movie": MagicMock(return_value="videoid", side_effect=send_error),
                "_set_uploaded_thumbnail": MagicMock(side_effect=thumbnail_error),
                "mark_uploaded": MagicMock(),
            }.items():
                stack.enter_context(patch.object(youtube_upload, name, value))
            result = youtube_upload.run_uploads(approved_review=review, service=object())
        return result, journal

    def test_estimated_quota_stops_before_attempt(self):
        result, journal = self.run_upload(can_upload=False)
        self.assertTrue(result["quota_stopped"])
        self.assertEqual(result["quota_source"], "estimate")
        journal.begin.assert_not_called()

    def test_youtube_quota_preserves_unconfirmed_attempt(self):
        result, journal = self.run_upload(send_error=http_error("uploadLimitExceeded"), movie_count=2)
        self.assertTrue(result["quota_stopped"])
        self.assertEqual(result["quota_source"], "youtube")
        self.assertIn("requires reconciliation", result["failed"][0]["reason"])
        journal.begin.assert_called_once()
        journal.finish.assert_not_called()

    def test_thumbnail_quota_preserves_confirmed_video(self):
        result, journal = self.run_upload(thumbnail_error=http_error("quotaExceeded"), movie_count=2)
        self.assertTrue(result["quota_stopped"])
        self.assertEqual(result["uploaded"][0]["youtube_id"], "videoid")
        self.assertIn("Thumbnail was not confirmed", result["warnings"][0])
        journal.begin.assert_called_once()
        journal.finish.assert_called_once()

    def test_other_upload_error_is_not_reported_as_quota(self):
        result, _ = self.run_upload(send_error=http_error("forbidden"))
        self.assertFalse(result["quota_stopped"])
        self.assertEqual(len(result["failed"]), 1)


class UploadQuotaDialogTests(unittest.TestCase):
    def setUp(self):
        self.gui = SimpleNamespace(_set_worker_controls=MagicMock(), set_feedback=MagicMock(),
                                   log=MagicMock(), _refresh_candidates=MagicMock())

    @patch("cot_gui.upload_gui.messagebox.showwarning")
    def test_estimate_dialog_explains_progress(self, showwarning):
        UploadGui._finish(self.gui, {"uploaded": [], "failed": [], "total_selected": 2,
                                     "quota_stopped": True, "quota_source": "estimate"})
        message = showwarning.call_args.args[1]
        self.assertIn("estimate", message)
        self.assertIn("0 of 2", message)
        self.assertIn("midnight Pacific", message)

    @patch("cot_gui.upload_gui.messagebox.showwarning")
    def test_server_quota_dialog_preserves_reconciliation_instruction(self, showwarning):
        UploadGui._finish(self.gui, {"uploaded": [], "failed": [{"folder": "f", "reason": "unconfirmed"}],
                                     "total_selected": 1, "quota_stopped": True, "quota_source": "youtube"})
        self.assertIn("Check Earlier Upload", showwarning.call_args.args[1])

    @patch("cot_gui.upload_gui.messagebox.showwarning")
    def test_preparation_quota_error_displays_warning_but_other_error_does_not(self, showwarning):
        UploadGui._finish(self.gui, error=http_error("quotaExceeded"))
        showwarning.assert_called_once()
        showwarning.reset_mock()
        UploadGui._finish(self.gui, error=http_error("forbidden"))
        showwarning.assert_not_called()


if __name__ == "__main__":
    unittest.main()
