import contextlib
import io
import unittest

import omcut_resolve as app


class CliTests(unittest.TestCase):
    def test_presets_have_prompts(self):
        self.assertIn("shorts", app.PRESETS)
        self.assertIn("mistakes", app.PRESETS)
        self.assertTrue(app.PRESETS["shorts"])
        self.assertTrue(app.PRESETS["mistakes"])

    def test_recipes_list_prints_names(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = app.main(["recipes", "list"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("shorts", text)
        self.assertIn("mistakes", text)

    def test_recipes_show_prints_prompt(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = app.main(["recipes", "show", "shorts"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), app.PRESETS["shorts"])

    def test_version_is_exposed(self):
        self.assertRegex(app.__version__, r"^\d+\.\d+\.\d+$")
