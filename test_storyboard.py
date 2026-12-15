import unittest

from storyboard import StoryboardValidationError, validate_storyboard


class StoryboardValidationTests(unittest.TestCase):
    def setUp(self):
        self.model = {"intent_groups": [{"id": "g1"}], "evidence": [{"id": "e1"}]}
        self.storyboard = {"opening_summary": "Change summary", "sections": [{"relevance": "This matters", "scenes": [{"layer": "overview", "visual": {"type": "diagram", "description": "Show component A leading to component B"}, "narration": "The system now links A to B.", "evidence_ids": ["e1"]}]}]}

    def test_accepts_traceable_storyboard(self):
        validate_storyboard(self.storyboard, self.model)

    def test_rejects_unknown_evidence(self):
        self.storyboard["sections"][0]["scenes"][0]["evidence_ids"] = ["missing"]
        with self.assertRaisesRegex(StoryboardValidationError, "unknown IDs"):
            validate_storyboard(self.storyboard, self.model)

    def test_rejects_missing_narration(self):
        del self.storyboard["sections"][0]["scenes"][0]["narration"]
        with self.assertRaisesRegex(StoryboardValidationError, "narration"):
            validate_storyboard(self.storyboard, self.model)


if __name__ == "__main__":
    unittest.main()
