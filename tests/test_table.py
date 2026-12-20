import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin

TODAY = date(2026, 12, 20)
FEATURES = [
    "alpha",
    "bash side effects",
    "per-file rollback",
    "works with any agent",
    "undo",
]


def project(name, has, stars=0, updated="2026-12-01"):
    return {
        "name": name,
        "url": "https://example.com/" + name,
        "stars": stars,
        "updated": updated,
        "has": has,
    }


def make_matrix(projects):
    return {
        "idea": "test idea",
        "features": list(FEATURES),
        "projects": projects,
        "similar_count": 0,
    }


def render(matrix):
    result = ideatwin.score(matrix, today=TODAY)
    out = io.StringIO()
    with redirect_stdout(out):
        ideatwin._print_score_text(matrix, result)
    return out.getvalue()


class FeatureTableAlignmentTest(unittest.TestCase):
    def test_each_mark_is_centered_under_its_feature_header(self):
        projects = [
            project("example/agent-rewind", [True, False, True, "partial", True]),
            project("example/undo-shell", [False, True, False, True, True]),
        ]
        lines = render(make_matrix(projects)).splitlines()
        start = lines.index("Feature table:")
        header = lines[start + 1]

        starts = []
        cursor = 0
        for feature in FEATURES:
            index = header.index(feature, cursor)
            starts.append(index)
            cursor = index + len(feature)

        for offset, proj in enumerate(projects):
            row = lines[start + 2 + offset]
            for index, (flag, feature) in enumerate(zip(proj["has"], FEATURES)):
                expected_mark = (
                    "✓" if flag is True else "◐" if flag == "partial" else "✗"
                )
                column = row[starts[index]:starts[index] + len(feature)]
                self.assertEqual(column.strip(), expected_mark)
                mark_index = row.index(expected_mark, starts[index])
                self.assertEqual(
                    mark_index,
                    starts[index] + (len(feature) - 1) // 2,
                )
                if index:
                    previous_end = starts[index - 1] + len(FEATURES[index - 1])
                    self.assertEqual(row[previous_end:starts[index]], "  ")


class PartialLineTest(unittest.TestCase):
    def test_partial_line_appears_under_missing_when_partial_features_exist(self):
        text = render(
            make_matrix([project("P", [True, "partial", False, "partial", False])])
        )
        self.assertIn("  missing: per-file rollback, undo", text)
        self.assertIn("  partial: bash side effects, works with any agent", text)
        lines = text.splitlines()
        self.assertEqual(
            lines.index("  partial: bash side effects, works with any agent"),
            lines.index("  missing: per-file rollback, undo") + 1,
        )
        self.assertLess(
            lines.index("  partial: bash side effects, works with any agent"),
            lines.index("Feature table:"),
        )

    def test_no_partial_line_when_closest_match_has_no_partial_features(self):
        text = render(
            make_matrix([project("P", [True, True, False, False, True])])
        )
        self.assertNotIn("  partial:", text)


if __name__ == "__main__":
    unittest.main()
