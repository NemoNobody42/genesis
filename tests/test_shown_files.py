"""Files an agent saved in its own folder and names in its answer."""

import os
import tempfile
import unittest
from pathlib import Path

import antigravity_box as box


class Shown(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.work = self.top / "work"
        (self.work / "notes").mkdir(parents=True)
        (self.work / ".git").mkdir()
        for name in ("plan.md", "notes/my list.md", ".git/config.txt", "empty.md"):
            (self.work / name).write_text("" if "empty" in name else "x")
        (self.top / "secret.md").write_text("x")

    def names(self, text):
        return [f.name for f in box.mentioned(text, self.work)]

    def test_named_files_are_found_once(self):
        self.assertEqual(self.names(f"Saved `{self.work.as_posix()}/plan.md`. See plan.md and [this](plan.md)."), ["plan.md"])
        self.assertEqual(self.names("It is in `notes/my list.md`."), ["my list.md"])
        self.assertEqual(self.names("Saved as plan.md."), ["plan.md"])

    def test_nothing_outside_its_folder(self):
        for text in ("`../secret.md`", (self.top / "secret.md").as_posix(), f"`{self.top / 'secret.md'}`", "`.git/config.txt`", "empty.md", "gone.md", "`notes`", "`" + "a" * 290 + "`"):
            self.assertEqual(self.names(text), [], text)

    def test_a_link_does_not_lead_out(self):
        try:
            os.symlink(self.top / "secret.md", self.work / "link.md")
        except OSError:
            self.skipTest("No right to make links here")
        self.assertEqual(self.names("link.md"), [])

    def test_no_more_than_five(self):
        for i in range(9):
            (self.work / f"n{i}.md").write_text("x")
        self.assertEqual(len(self.names(" ".join(f"n{i}.md" for i in range(9)))), 5)


if __name__ == "__main__":
    unittest.main()
