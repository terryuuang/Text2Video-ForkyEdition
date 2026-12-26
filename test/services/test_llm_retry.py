"""Retry-contract tests for app.services.llm (added by hemres review 2026-12-26).

Contract under test:
1. `_max_retries` applies to real LLM failures. `_generate_response` never
   raises; it returns an "Error: ..." string, which the pre-fix loops treated
   as a successful result (generate_script) or returned immediately
   (generate_terms) — so one transient 429/timeout ended the retry budget.
2. On total exhaustion the "Error: " string is still returned, because
   webui/Main.py displays it and task._start()/task.generate_terms use it to
   fail the task.
3. task.generate_terms must not let an "Error: ..." string pass as a
   non-empty term list — downstream it becomes one stock-video query per
   character.
"""

import unittest
from unittest.mock import patch

from app.models import const
from app.models.schema import VideoParams
from app.services import llm
from app.services import state as sm
from app.services import task as tm


class TestScriptRetry(unittest.TestCase):
    @patch("app.services.llm._generate_response")
    def test_transient_errors_are_retried_until_success(self, gen):
        gen.side_effect = ["Error: timeout", "Error: 429 too many requests", "腳本內容"]
        out = llm.generate_script("測試主題")
        self.assertEqual(out, "腳本內容")
        self.assertEqual(gen.call_count, 3)

    @patch("app.services.llm._generate_response")
    def test_exhausted_retries_keep_error_prefix_contract(self, gen):
        gen.return_value = "Error: connection refused"
        out = llm.generate_script("測試主題")
        self.assertIn("Error: ", out)
        # The failure must consume the documented retry budget, not 1 call.
        self.assertEqual(gen.call_count, llm._max_retries)

    @patch("app.services.llm._generate_response")
    def test_quota_exhaustion_fails_task_instead_of_becoming_the_script(self, gen):
        # Pre-fix: the quota page text stayed in final_script WITHOUT the
        # "Error: " prefix, so task._start() accepted it as a valid script.
        gen.return_value = "感謝使用，當日額度已消耗完"
        out = llm.generate_script("測試主題")
        self.assertIn("Error: ", out)


class TestTermsRetry(unittest.TestCase):
    @patch("app.services.llm._generate_response")
    def test_transient_error_then_valid_list(self, gen):
        gen.side_effect = ["Error: 500 server error", '["money", "savings"]']
        out = llm.generate_terms("subject", "script text")
        self.assertEqual(out, ["money", "savings"])
        self.assertEqual(gen.call_count, 2)

    @patch("app.services.llm._generate_response")
    def test_exhausted_retries_return_error_string(self, gen):
        gen.return_value = "Error: api_key is not set"
        out = llm.generate_terms("subject", "script text")
        self.assertEqual(out, "Error: api_key is not set")
        self.assertEqual(gen.call_count, llm._max_retries)


class TestTaskTermsContract(unittest.TestCase):
    @patch("app.services.llm.generate_terms", return_value="Error: provider down")
    def test_error_string_fails_task_instead_of_becoming_search_terms(self, gen):
        task_id = "t-terms-error-contract"
        params = VideoParams(video_subject="x", video_source="pexels")
        out = tm.generate_terms(task_id, params, "一段腳本")
        self.assertIsNone(out)
        task = sm.state.get_task(task_id)
        self.assertEqual(task["state"], const.TASK_STATE_FAILED)


if __name__ == "__main__":
    unittest.main()
