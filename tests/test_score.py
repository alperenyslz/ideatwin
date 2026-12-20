import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from unittest.mock import patch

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


def make_matrix(projects, similar_count=0, features=None):
    return {
        "idea": "test idea",
        "features": list(features if features is not None else FEATURES),
        "projects": projects,
        "similar_count": similar_count,
    }


def make_short_matrix(projects, similar_count=0):
    return {
        "idea": "test idea",
        "features": ["a", "b"],
        "projects": projects,
        "similar_count": similar_count,
    }


class ScoreTest(unittest.TestCase):
    def test_closest_is_20_for_three_of_five_features(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, False, False], stars=10)]),
            today=TODAY,
        )
        self.assertEqual(result["breakdown"]["closest"], 20)
        self.assertEqual(result["score"], 57)

    def test_closest_match_reports_name_url_overlap_and_missing(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, False, False], stars=10)]),
            today=TODAY,
        )
        self.assertEqual(
            result["closest_match"],
            {
                "name": "P",
                "url": "https://example.com/P",
                "overlap": 0.6,
                "missing": ["d", "e"],
                "partial": [],
            },
        )

    def test_projects_list_overlap_for_each_project(self):
        result = ideatwin.score(
            make_matrix([
                project("P1", [True, True, True, False, False]),
                project("P2", [True, False, False, False, False]),
            ]),
            today=TODAY,
        )
        self.assertEqual(
            result["projects"],
            [{"name": "P1", "overlap": 0.6}, {"name": "P2", "overlap": 0.2}],
        )

    def test_crowd_scales_with_similar_count(self):
        expected = [(0, 20, 100), (9, 10, 90), (99, 0, 80), (500, 0, 80)]
        for similar_count, crowd, total in expected:
            with self.subTest(similar_count=similar_count):
                result = ideatwin.score(make_matrix([], similar_count=similar_count), today=TODAY)
                self.assertEqual(result["breakdown"]["crowd"], crowd)
                self.assertEqual(result["score"], total)

    def test_leader_counts_projects_below_half_overlap(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, False, False, False], stars=5000)]),
            today=TODAY,
        )
        self.assertEqual(result["breakdown"]["leader"], 13)
        self.assertEqual(result["score"], 63)

    def test_leader_alive_project_with_99_stars_scores_14(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, False, False], stars=99, updated="2026-12-01")]),
            today=TODAY,
        )
        self.assertEqual(result["breakdown"]["leader"], 14)
        self.assertEqual(result["breakdown"]["freshness"], 0)
        self.assertEqual(result["score"], 54)

    def test_leader_stale_project_with_99_stars_scores_17(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, False, False], stars=99, updated="2025-01-01")]),
            today=TODAY,
        )
        self.assertEqual(result["breakdown"]["leader"], 17)
        self.assertEqual(result["breakdown"]["freshness"], 10)
        self.assertEqual(result["score"], 67)

    def test_leader_treats_null_stars_as_zero(self):
        result = ideatwin.score(
            make_matrix([project("P", [True, True, True, False, False], stars=None, updated="2026-12-01")]),
            today=TODAY,
        )
        self.assertEqual(result["breakdown"]["leader"], 20)
        self.assertEqual(result["score"], 60)

    def test_leader_uses_max_overlap_weighted_strength(self):
        result = ideatwin.score(
            make_matrix([
                project("A", [True, True, True, False, False], stars=99, updated="2025-01-01"),
                project("B", [True, True, True, False, False], stars=5, updated="2026-12-01"),
            ]),
            today=TODAY,
        )
        self.assertEqual(result["closest_match"]["name"], "A")
        self.assertEqual(result["breakdown"]["leader"], 17)
        self.assertEqual(result["breakdown"]["freshness"], 5)
        self.assertEqual(result["score"], 62)

    def test_freshness_counts_null_and_old_updates_as_abandoned(self):
        result = ideatwin.score(
            make_matrix([
                project("fresh1", [False] * 5, updated="2026-12-01"),
                project("old", [False] * 5, updated="2025-06-01"),
                project("null", [False] * 5, updated=None),
                project("fresh2", [False] * 5, updated="2026-01-01"),
            ]),
            today=TODAY,
        )
        self.assertEqual(result["breakdown"]["freshness"], 5)
        self.assertEqual(result["score"], 95)

    def test_no_projects_is_open_space_with_null_closest_match(self):
        result = ideatwin.score(make_matrix([], similar_count=0), today=TODAY)
        self.assertEqual(
            result["breakdown"],
            {"closest": 50, "crowd": 20, "leader": 20, "freshness": 10},
        )
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["verdict"], "OPEN_SPACE")
        self.assertEqual(result["verdict_text"], "Open space: validate demand")
        self.assertIsNone(result["closest_match"])
        self.assertEqual(result["projects"], [])

    def test_verdict_already_exists_wins_first(self):
        result = ideatwin.score(
            make_matrix(
                [project("P", [True] * 5, stars=1000, updated="2026-12-01")],
                similar_count=500,
            ),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "ALREADY_EXISTS")
        self.assertEqual(result["verdict_text"], "Already exists: use it or contribute")
        self.assertEqual(
            result["breakdown"],
            {"closest": 0, "crowd": 0, "leader": 5, "freshness": 0},
        )
        self.assertEqual(result["score"], 5)

    def test_verdict_crowded_beats_similar_no_winner(self):
        result = ideatwin.score(
            make_matrix(
                [project("P", [True, True, True, False, False], stars=1000, updated="2026-12-01")],
                similar_count=50,
            ),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "CROWDED")
        self.assertEqual(result["verdict_text"], "Crowded: walk away")
        self.assertEqual(
            result["breakdown"],
            {"closest": 20, "crowd": 3, "leader": 11, "freshness": 0},
        )
        self.assertEqual(result["score"], 34)

    def test_verdict_similar_no_winner(self):
        result = ideatwin.score(
            make_matrix(
                [project("P", [True, True, False, False, False], stars=5, updated="2026-12-01")],
                similar_count=9,
            ),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "SIMILAR_NO_WINNER")
        self.assertEqual(result["verdict_text"], "Similar exists, no winner: build a better one")
        self.assertEqual(result["score"], 58)

    def test_crowded_requires_alive_strong_leader(self):
        result = ideatwin.score(
            make_matrix(
                [project("P", [True, True, False, False, False], stars=5000, updated="2025-01-01")],
                similar_count=99,
            ),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "SIMILAR_NO_WINNER")
        self.assertEqual(result["score"], 56)

    def test_crowded_requires_leader_with_at_least_1000_stars(self):
        result = ideatwin.score(
            make_matrix(
                [project("P", [True, True, False, False, False], stars=999, updated="2026-12-01")],
                similar_count=99,
            ),
            today=TODAY,
        )
        self.assertEqual(result["verdict"], "SIMILAR_NO_WINNER")
        self.assertEqual(result["score"], 44)

    def test_empty_features_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            ideatwin.score(make_matrix([], features=[]), today=TODAY)
        self.assertIn("feature", str(ctx.exception).lower())

    def test_has_length_mismatch_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            ideatwin.score(make_matrix([project("P", [True])]), today=TODAY)
        self.assertIn("has", str(ctx.exception).lower())


class ScoreValidationTest(unittest.TestCase):
    def test_non_object_matrix_raises_value_error(self):
        with self.assertRaises(ValueError):
            ideatwin.score([], today=TODAY)

    def test_features_must_be_non_empty_list_of_strings(self):
        for features in ("ab", [], [1], None):
            with self.subTest(features=features):
                matrix = make_short_matrix([])
                matrix["features"] = features
                with self.assertRaises(ValueError):
                    ideatwin.score(matrix, today=TODAY)

    def test_projects_must_be_list_of_objects(self):
        for projects in ("x", {}, [1]):
            with self.subTest(projects=projects):
                with self.assertRaises(ValueError):
                    ideatwin.score(make_short_matrix(projects), today=TODAY)

    def test_has_flags_must_be_real_booleans(self):
        for has in (["false", "false"], [0, 1], ["true", False], [1, 0]):
            with self.subTest(has=has):
                matrix = make_short_matrix([{"name": "P", "url": "", "stars": None, "updated": None, "has": has}])
                with self.assertRaises(ValueError):
                    ideatwin.score(matrix, today=TODAY)

    def test_similar_count_must_be_non_negative_int(self):
        for count in (-1, 1.5, "3", True, None):
            with self.subTest(count=count):
                with self.assertRaises(ValueError):
                    ideatwin.score(make_short_matrix([], similar_count=count), today=TODAY)

    def test_cli_rejects_list_matrix_with_exit_two(self):
        err = io.StringIO()
        with patch("sys.stdin", io.StringIO("[]")):
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = ideatwin.main(["score", "-", "--json"])
        self.assertEqual(code, 2)
        self.assertTrue(err.getvalue().strip())

    def test_cli_rejects_string_has_flags_with_exit_two(self):
        matrix = make_short_matrix([
            {"name": "P", "url": "", "stars": None, "updated": None, "has": ["false", "false"]}
        ])
        err = io.StringIO()
        with patch("sys.stdin", io.StringIO(json.dumps(matrix))):
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = ideatwin.main(["score", "-", "--json"])
        self.assertEqual(code, 2)
        self.assertTrue(err.getvalue().strip())


class LeaderStrongQualifyingOnlyTest(unittest.TestCase):
    def test_non_qualifying_giant_does_not_make_crowded(self):
        matrix = make_short_matrix(
            [{"name": "big", "url": "", "stars": 2500, "updated": "2026-12-10", "has": [False, False]}],
            similar_count=50,
        )
        result = ideatwin.score(matrix, today=TODAY)
        self.assertEqual(result["verdict"], "OPEN_SPACE")

    def test_adding_small_qualifying_project_gives_similar_no_winner(self):
        matrix = make_short_matrix(
            [
                {"name": "big", "url": "", "stars": 2500, "updated": "2026-12-10", "has": [False, False]},
                {"name": "small", "url": "", "stars": 5, "updated": "2026-12-10", "has": [True, False]},
            ],
            similar_count=50,
        )
        result = ideatwin.score(matrix, today=TODAY)
        self.assertEqual(result["verdict"], "SIMILAR_NO_WINNER")

    def test_qualifying_strong_leader_still_crowded(self):
        matrix = make_short_matrix(
            [{"name": "big", "url": "", "stars": 2500, "updated": "2026-12-10", "has": [True, False]}],
            similar_count=50,
        )
        result = ideatwin.score(matrix, today=TODAY)
        self.assertEqual(result["verdict"], "CROWDED")


class ProjectFieldValidationTest(unittest.TestCase):
    def test_stars_must_be_non_negative_int_or_null(self):
        for stars in (-1, 1.5, "2500", True, False):
            with self.subTest(stars=stars):
                matrix = make_short_matrix(
                    [{"name": "P", "url": "", "stars": stars, "updated": None, "has": [True, False]}]
                )
                with self.assertRaises(ValueError):
                    ideatwin.score(matrix, today=TODAY)

    def test_name_must_be_a_string(self):
        for name in (None, 5, ["P"]):
            with self.subTest(name=name):
                matrix = make_short_matrix(
                    [{"name": name, "url": "", "stars": None, "updated": None, "has": [True, False]}]
                )
                with self.assertRaises(ValueError):
                    ideatwin.score(matrix, today=TODAY)

    def test_cli_rejects_bad_stars_with_exit_two(self):
        matrix = make_short_matrix(
            [{"name": "P", "url": "", "stars": -3, "updated": None, "has": [True, False]}]
        )
        err = io.StringIO()
        with patch("sys.stdin", io.StringIO(json.dumps(matrix))):
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = ideatwin.main(["score", "-", "--json"])
        self.assertEqual(code, 2)
        self.assertTrue(err.getvalue().strip())


if __name__ == "__main__":
    unittest.main()
