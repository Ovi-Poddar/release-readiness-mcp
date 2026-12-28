"""Exercise the dashboard and its local MCP child process."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "Install the dashboard extra")
class DashboardTests(unittest.TestCase):
    def test_stale_assessment_save_and_source_switch(self):
        from streamlit.testing.v1 import AppTest

        with tempfile.TemporaryDirectory() as output:
            with patch.dict("os.environ", {"RELEASE_READINESS_BRIEFS": output}):
                app = AppTest.from_file(str(ROOT / "scripts" / "dashboard.py"), default_timeout=35).run()
                self.assertFalse(app.exception, app.exception)
                submit = next(button for button in app.button if button.label == "Assess pull request")
                submit.click().run()
                self.assertFalse(app.exception, app.exception)
                self.assertEqual("Insufficient evidence", app.warning[0].value)
                self.assertEqual(["Passed", "Stale"], list(app.dataframe[0].value["Result"]))
                app.button(key="save_brief").click().run()
                self.assertFalse(app.exception, app.exception)
                saved = list(Path(output).glob("*.md"))
                self.assertEqual(1, len(saved))
                self.assertIn("stale", saved[0].read_text(encoding="utf-8"))
                app.radio(key="evidence_source").set_value("Live GitHub").run()
                self.assertFalse(app.exception, app.exception)
                self.assertEqual(0, len(app.dataframe))
                self.assertEqual("GitHub pull request URL or number", app.text_input[0].label)
