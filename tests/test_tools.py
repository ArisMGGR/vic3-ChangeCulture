"""Unit tests for tools/generate.py and tools/wizard.py (no game install needed).

    python -m unittest discover -s tests
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import generate as gen  # noqa: E402
import wizard  # noqa: E402

CULTURES = {"romanian": "romanian = {\n}", "greek": "greek = {\n}"}
RELIGIONS = {"orthodox": "orthodox = {\n}"}


def load(text):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "custom_entries.toml"
        p.write_text(text, encoding="utf-8")
        return gen.load_config(p, CULTURES, RELIGIONS)


class LoadConfig(unittest.TestCase):
    def test_valid_entries(self):
        cu, rel = load('[[culture]]\nname = "Danubian"\nbase = "romanian"\nplural = "Danubians"\n'
                       'color = [1, 2, 3]\n[[religion]]\nname = "Reformed"\nbase = "orthodox"\n')
        self.assertEqual(cu[0]["key"], "cnf_cu_danubian")
        self.assertEqual(cu[0]["plural"], "Danubians")
        self.assertEqual(cu[0]["color"], [1, 2, 3])
        self.assertEqual(rel[0]["key"], "cnf_rel_reformed")
        self.assertEqual(len(rel[0]["color"]), 3)

    def test_missing_file(self):
        self.assertEqual(gen.load_config(Path("does_not_exist.toml"), CULTURES, RELIGIONS), ([], []))

    def test_rejected(self):
        bad = {
            "unknown base": '[[culture]]\nname = "A"\nbase = "nope"\n',
            "no ascii name": '[[culture]]\nname = "Ελληνες"\nbase = "romanian"\n',
            "blank name": '[[culture]]\nname = "   "\nbase = "romanian"\n',
            "int id": '[[culture]]\nname = "A"\nid = 5\nbase = "romanian"\n',
            "int name": '[[culture]]\nname = 5\nbase = "romanian"\n',
            "list base": '[[culture]]\nname = "A"\nbase = ["romanian"]\n',
            "int color": '[[culture]]\nname = "A"\nbase = "romanian"\ncolor = 5\n',
            "bool color": '[[culture]]\nname = "A"\nbase = "romanian"\ncolor = [true, 0, 0]\n',
            "big color": '[[culture]]\nname = "A"\nbase = "romanian"\ncolor = [256, 0, 0]\n',
            "empty plural": '[[culture]]\nname = "A"\nbase = "romanian"\nplural = ""\n',
            "single table": '[culture]\nname = "A"\nbase = "romanian"\n',
            "unknown field": '[[culture]]\nname = "A"\nbase = "romanian"\ncolour = [1, 2, 3]\n',
            "unknown section": '[[cultures]]\nname = "A"\nbase = "romanian"\n',
            "markup in name": '[[culture]]\nname = "A [New] #2"\nbase = "romanian"\n',
            "markup in plural": '[[culture]]\nname = "A"\nbase = "romanian"\nplural = "A$s"\n',
            "duplicate":'[[culture]]\nname = "A"\nbase = "romanian"\n[[culture]]\nname = "a"\nbase = "greek"\n',
        }
        for label, text in bad.items():
            with self.subTest(label), self.assertRaises(SystemExit):
                load(text)

    def test_id_overrides_non_ascii_name(self):
        cu, _ = load('[[culture]]\nname = "Ελληνες"\nid = "hellenes"\nbase = "greek"\n')
        self.assertEqual(cu[0]["key"], "cnf_cu_hellenes")


class LetterGroups(unittest.TestCase):
    def test_groups_respect_max_and_order(self):
        items = [(f"k{i}", f"{chr(65 + i % 26)}name{i}") for i in range(200)]
        groups = gen.letter_groups(items)
        self.assertEqual(sum(len(g) for _, g in groups), 200)
        for letters, g in groups:
            self.assertTrue(len(g) <= gen.GROUP_MAX or len(letters) == 1)
        flat = [letter for letters, _ in groups for letter in letters]
        self.assertEqual(flat, sorted(flat))


class ParseColor(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(wizard.parse_color("120 60 180"), [120, 60, 180])
        self.assertEqual(wizard.parse_color("#7838B4"), [120, 56, 180])
        self.assertEqual(wizard.parse_color("[1, 2, 3]"), [1, 2, 3])
        self.assertIsNone(wizard.parse_color("256 0 0"))
        self.assertIsNone(wizard.parse_color("red"))


class WizardLoad(unittest.TestCase):
    def test_entry_without_name_exits_cleanly(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "custom_entries.toml"
            p.write_text('[[culture]]\nbase = "romanian"\n', encoding="utf-8")
            with self.assertRaises(SystemExit):
                wizard.load(p)

    def test_unknown_section_or_field_exits_instead_of_dropping(self):
        for text in ('[[culture]]\nname = "A"\nbase = "romanian"\n[[cultures]]\nname = "B"\nbase = "greek"\n',
                     '[[culture]]\nname = "A"\nbase = "romanian"\ncolour = [1, 2, 3]\n',
                     '[[culture]]\nname = "A"\nbase = "romanian"\ncolor = 5\n',
                     '[[culture]]\nname = "A"\nbase = "romanian"\nid = 5\n'):
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "custom_entries.toml"
                p.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaises(SystemExit):
                    wizard.load(p)

    def test_markup_name_is_rejected(self):
        answers = iter(["Alpha #2", "Alpha", "romanian", "Alphas", "", "y"])
        printed = []
        import builtins
        old_input, old_print = builtins.input, builtins.print
        builtins.input = lambda prompt="": next(answers)
        builtins.print = lambda *a, **k: printed.append(" ".join(map(str, a)))
        try:
            data = type("D", (), {"bases": {"culture": {"romanian": "Romanian"}, "religion": {}}})()
            data.find = lambda kind, text: wizard.GameData.find(data, kind, text)
            e = wizard.edit_entry("culture", {"culture": [], "religion": []}, data)
        finally:
            builtins.input, builtins.print = old_input, old_print
        self.assertEqual(e["name"], "Alpha")
        self.assertTrue(any("can't contain" in line for line in printed))


if __name__ == "__main__":
    unittest.main()
