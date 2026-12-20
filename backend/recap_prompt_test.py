"""Offline checks for short-session reports and their evidence boundary."""

import unittest
from unittest.mock import patch

from backend.report_service import build_report
from backend.schemas import CandidateAnswer, ExamSession


class RecapPromptTests(unittest.TestCase):
    def test_short_report_needs_only_one_supported_example(self):
        session = ExamSession(session_id="example", candidate_answers=[
            CandidateAnswer(phase="identity", question="Name?", answer="Excluded"),
            CandidateAnswer(phase="part1", question="What do you play?", answer="My friends likes tennis."),
        ])
        assessment = """## Overall band estimate
Band 6.0 is tentative for one answer.
## Skill breakdown
- **Fluency and Coherence:** A short answer.
- **Lexical Resource:** Clear vocabulary.
- **Grammar:** Check agreement.
## Three recurring spoken-language problems
- Answer 1 has an agreement error.
## Corrected examples
> Original: My friends likes tennis.
> Better: My friends like tennis.
## Next-session practice tasks
- Practise plural subjects with like."""
        with patch("backend.report_service.call_model", return_value=assessment) as model:
            report = build_report(session)
        model.assert_called_once()
        self.assertEqual(model.call_args.kwargs["operation"], "report")
        prompt = model.call_args.args[0][-1]["content"]
        self.assertNotIn("Excluded", prompt)
        self.assertEqual(prompt.count("> Original:"), 1)
        self.assertIn("up to three", prompt)
        self.assertEqual(report.count("> Better:"), 1)
        self.assertIn("Answer 1 has an agreement error.", report)
        self.assertIn("Practise plural subjects", report)
        self.assertIn("Band 6.0", report)

    def test_identity_alone_never_requests_an_assessment(self):
        session = ExamSession(session_id="intro", candidate_answers=[
            CandidateAnswer(phase="identity", question="Name?", answer="Excluded"),
        ])
        with patch("backend.report_service.call_model") as model:
            report = build_report(session)
        model.assert_not_called()
        self.assertNotIn("band", report.lower())
