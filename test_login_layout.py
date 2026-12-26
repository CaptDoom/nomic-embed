import unittest
from streamlit.testing.v1 import AppTest


class LoginLayoutTests(unittest.TestCase):
    def test_login_fields_in_center_column(self):
        def screen():
            from ui import show_login_page
            show_login_page()
        app = AppTest.from_function(screen).run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.columns), 3)
        self.assertEqual(len(app.columns[0].text_input), 0)
        self.assertEqual(len(app.columns[2].text_input), 0)
        labels = [widget.label for widget in app.columns[1].text_input]
        self.assertIn("Username", labels)
        self.assertIn("Password", labels)
        self.assertTrue(any("Pine Strike Signallers" in block.value for block in app.markdown))
