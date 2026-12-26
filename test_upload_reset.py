import unittest
from unittest.mock import MagicMock, patch

import presence_ui


class UploadResetTests(unittest.TestCase):
    def render(self, state, failure=None, submitted=True):
        ui = MagicMock()
        ui.session_state = state
        ui.form_submit_button.return_value = submitted
        ui.file_uploader.return_value.getvalue.return_value = b"photo"
        person = dict(user_id=1, name="Test User", photo=None)
        with patch.object(presence_ui, "st", ui), \
             patch.object(presence_ui, "list_activity", return_value=[person]), \
             patch.object(presence_ui, "save_photo", side_effect=failure) as save:
            presence_ui.render_profile.__wrapped__("token", 1)
        return ui, save

    def test_success_clears_selection_on_next_render(self):
        state = {}
        ui, save = self.render(state)
        save.assert_called_once_with("token", b"photo")
        self.assertEqual(state["profile_photo_upload_version"], 1)
        ui.rerun.assert_called_once_with(scope="fragment")
        next_ui, _ = self.render(state, submitted=False)
        self.assertNotEqual(ui.file_uploader.call_args.kwargs["key"],
                            next_ui.file_uploader.call_args.kwargs["key"])
        next_ui.success.assert_called_once()
        self.assertNotIn("profile_photo_saved", state)

    def test_failed_save_keeps_selection(self):
        state = {"profile_photo_upload_version": 2}
        ui, _ = self.render(state, failure=ValueError("Invalid image"))
        self.assertEqual(state["profile_photo_upload_version"], 2)
        ui.rerun.assert_not_called()
        ui.error.assert_called_once_with("Invalid image")
        self.assertNotIn("profile_photo_saved", state)


if __name__ == "__main__":
    unittest.main()
