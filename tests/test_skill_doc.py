import os
import unittest


class SkillDocTest(unittest.TestCase):
    def test_skill_requires_score_json_and_notes_loose_stackoverflow(self):
        path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "..",
            "skills",
            "ideatwin",
            "SKILL.md",
        )
        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("ideatwin.py score matrix.json --json", content)
        self.assertIn("Stack Overflow search matches loosely", content)


if __name__ == "__main__":
    unittest.main()
