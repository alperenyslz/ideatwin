import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin

TODAY = date(2026, 12, 19)
FEATURES = ["a", "b", "c", "d", "e"]


def project(name, has, stars=0, updated="2026-12-01"):
    return {
        "name": name,
        "url": "https://example.com/" + name,
        "stars": stars,
        "updated": updated,
        "has": has,
    }


def make_matrix(projects, similar_count=0):
    return {
        "idea": "test idea",
        "features": list(FEATURES),
        "projects": projects,
        "similar_count": similar_count,
    }


class PartialOverlapTest(unittest.TestCase):
    def test_partial_entry_counts_half_in_overlap(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, "partial", False])]),
            today=TODAY,
        )
        self.assertEqual(result["projects"], [{"name": "P", "overlap": 0.7}])


class PartialValidationTest(unittest.TestCase):
    def test_unknown_has_value_raises_value_error_with_message(self):
        with self.assertRaises(ValueError) as ctx:
            ideatwin.score(
                make_matrix([project("P", [True, "maybe", False, False, False])]),
                today=TODAY,
            )
        self.assertEqual(
            str(ctx.exception),
            'project \'P\': \'has\' entries must be true, false or "partial"',
        )


class ClosestMatchPartialTest(unittest.TestCase):
    def test_closest_match_lists_partial_features_and_keeps_missing_false_only(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, "partial", False, "partial", False])]),
            today=TODAY,
        )
        self.assertEqual(result["closest_match"]["partial"], ["b", "d"])
        self.assertEqual(result["closest_match"]["missing"], ["c", "e"])


class BorderlineTest(unittest.TestCase):
    def test_four_of_five_true_is_already_exists_and_borderline(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, True, False])]),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "ALREADY_EXISTS")
        self.assertTrue(result["borderline"])

    def test_three_projects_all_true_is_not_borderline(self):
        result = ideatwin.score(
            make_matrix([
                project("A", [True] * 5),
                project("B", [True] * 5),
                project("C", [True] * 5),
            ]),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "ALREADY_EXISTS")
        self.assertFalse(result["borderline"])

    def test_three_true_one_partial_is_similar_no_winner_and_borderline(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, "partial", False])]),
            today=TODAY,
        )
        self.assertEqual(result["closest_match"]["overlap"], 0.7)
        self.assertEqual(result["verdict"], "SIMILAR_NO_WINNER")
        self.assertTrue(result["borderline"])

    def test_no_projects_is_not_borderline(self):
        result = ideatwin.score(make_matrix([]), today=TODAY)
        self.assertEqual(result["verdict"], "OPEN_SPACE")
        self.assertFalse(result["borderline"])

    def test_partial_mark_can_flip_verdict_to_crowded(self):
        result = ideatwin.score(
            make_matrix(
                [project("P", [True, True, False, False, False], stars=1000)],
                similar_count=50,
            ),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "SIMILAR_NO_WINNER")
        self.assertTrue(result["borderline"])


class PartialTextOutputTest(unittest.TestCase):
    def _run_cli(self, matrix):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "matrix.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(matrix, handle)
            out = io.StringIO()
            with redirect_stdout(out):
                code = ideatwin.main(["score", path, "--today", "2026-12-19"])
        self.assertEqual(code, 0)
        return out.getvalue()

    def test_feature_table_shows_partial_as_half_circle(self):
        text = self._run_cli(
            make_matrix([project("P", [True, True, True, "partial", False])])
        )
        self.assertIn("◐", text)

    def test_borderline_verdict_prints_borderline_line(self):
        text = self._run_cli(
            make_matrix([project("P", [True, True, True, True, False])])
        )
        self.assertIn(
            "Borderline: one feature mark would change the verdict", text
        )

    def test_non_borderline_verdict_has_no_borderline_line(self):
        text = self._run_cli(
            make_matrix([project("P", [True] * 5)])
        )
        self.assertNotIn("Borderline:", text)


if __name__ == "__main__":
    unittest.main()
