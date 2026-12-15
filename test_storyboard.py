import unittest
from unittest.mock import patch

from storyboard import AISettings, StoryboardValidationError, _strip_code_fences, validate_storyboard


class StoryboardValidationTests(unittest.TestCase):
    def setUp(self):
        self.model = {"intent_groups": [{"id": "g1"}], "evidence": [{"id": "e1"}]}
        self.storyboard = {"opening_summary": "Change summary", "sections": [{"relevance": "This matters", "scenes": [{"layer": "overview", "visual": {"type": "diagram", "description": "Show component A leading to component B"}, "narration": "The system now links A to B.", "evidence_ids": ["e1"]}]}]}

    def test_accepts_traceable_storyboard(self):
        validate_storyboard(self.storyboard, self.model)

    def test_accepts_multiple_sections_with_independent_layer_progression(self):
        multi_model = {"intent_groups": [{"id": "g1"}, {"id": "g2"}], "evidence": [{"id": "e1"}, {"id": "e2"}]}
        multi_sb = {
            "opening_summary": "Two groups changed.",
            "sections": [
                {
                    "relevance": "Group 1 matters",
                    "scenes": [
                        {"layer": "overview", "visual": {"type": "graphic", "description": "A -> B"}, "narration": "First overview.", "evidence_ids": ["e1"]},
                        {"layer": "implementation", "visual": {"type": "diagram", "description": "C -> D"}, "narration": "First implementation.", "evidence_ids": ["e1"]},
                    ],
                },
                {
                    "relevance": "Group 2 matters",
                    "scenes": [
                        {"layer": "overview", "visual": {"type": "graphic", "description": "E -> F"}, "narration": "Second overview.", "evidence_ids": ["e2"]},
                        {"layer": "architecture", "visual": {"type": "semantic_map", "description": "G -> H"}, "narration": "Second architecture.", "evidence_ids": ["e2"]},
                    ],
                },
            ],
        }
        validate_storyboard(multi_sb, multi_model)

    def test_rejects_regressing_layers_within_a_section(self):
        self.storyboard["sections"][0]["scenes"] = [
            {"layer": "implementation", "visual": {"type": "diagram", "description": "A -> B"}, "narration": "Details first.", "evidence_ids": ["e1"]},
            {"layer": "overview", "visual": {"type": "graphic", "description": "C -> D"}, "narration": "Overview last.", "evidence_ids": ["e1"]},
        ]
        with self.assertRaisesRegex(StoryboardValidationError, "sections\\[0\\]"):
            validate_storyboard(self.storyboard, self.model)

    def test_accepts_code_visual_type(self):
        self.storyboard["sections"][0]["scenes"][0]["visual"] = {
            "type": "code",
            "description": "Highlights the new context argument",
            "file": "app.py",
            "highlight": ["ctx"],
        }
        validate_storyboard(self.storyboard, self.model)

    def test_rejects_non_numeric_chart_visual(self):
        self.storyboard["sections"][0]["scenes"][0]["visual"] = {
            "type": "chart",
            "description": "Just a text summary without numeric metrics",
        }
        with self.assertRaisesRegex(StoryboardValidationError, "chart"):
            validate_storyboard(self.storyboard, self.model)

    def test_rejects_unknown_evidence(self):
        self.storyboard["sections"][0]["scenes"][0]["evidence_ids"] = ["missing"]
        with self.assertRaisesRegex(StoryboardValidationError, "unknown IDs"):
            validate_storyboard(self.storyboard, self.model)

    def test_rejects_missing_narration(self):
        del self.storyboard["sections"][0]["scenes"][0]["narration"]
        with self.assertRaisesRegex(StoryboardValidationError, "narration"):
            validate_storyboard(self.storyboard, self.model)

    def test_strip_code_fences_handles_markdown_json(self):
        self.assertEqual(_strip_code_fences('```json\n{"a": 1}\n```'), '{"a": 1}')
        self.assertEqual(_strip_code_fences('{"a": 1}'), '{"a": 1}')

    def test_ai_settings_defaults_to_gemini_with_gemini_api_key(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "gm-test"}, clear=True):
            settings = AISettings.from_env()
        self.assertEqual(settings.api_key, "gm-test")
        self.assertIn("generativelanguage.googleapis.com", settings.base_url)
        self.assertIn("gemini", settings.model)

    def test_ai_settings_falls_back_to_openai_api_key_and_defaults(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "sk-test"}, clear=True):
            settings = AISettings.from_env()
        self.assertEqual(settings.api_key, "sk-test")
        self.assertIn("openai.com", settings.base_url)
        self.assertTrue(settings.model)


if __name__ == "__main__":
    unittest.main()
