"""Auth-wiring contract tests (hemres review 2026-12-26).

Contract:
1. With `app.api_key` empty (the shipped default) the API stays open — the
   WebUI and local clients keep working with no headers.
2. With `app.api_key` set, every request without the exact x-api-key header
   gets 401. Pre-fix this was impossible to enable at all: the dependency
   was commented out, and verify_token itself answered 401 for the empty
   default (None != ""), so uncommenting it would have broken open mode.
3. Source pin: both v1 routers must carry the dependency (a silent
   re-comment-out regresses it to open-even-with-key).
"""

import unittest
from unittest.mock import patch

from app.controllers import base
from app.controllers.base import verify_token
from app.models.exception import HttpException


class FakeRequest:
    def __init__(self, headers=None):
        self.headers = headers or {}
        self.url = "http://host/api/v1/videos"


class TestVerifyToken(unittest.TestCase):
    def test_open_mode_no_key_configured_passes(self):
        with patch.dict(base.config.app, {"api_key": ""}, clear=False):
            verify_token(FakeRequest())  # no header at all

    def test_key_configured_requires_exact_header(self):
        with patch.dict(base.config.app, {"api_key": "s3cret"}, clear=False):
            verify_token(FakeRequest({"x-api-key": "s3cret"}))
            for headers in ({}, {"x-api-key": "wrong"}, {"x-api-key": ""}):
                with self.assertRaises(HttpException, msg=str(headers)):
                    verify_token(FakeRequest(headers))


class TestRoutersWired(unittest.TestCase):
    def test_v1_routers_depend_on_verify_token(self):
        from app.controllers.v1 import llm as llm_controller
        from app.controllers.v1 import video as video_controller

        for controller in (video_controller, llm_controller):
            # router.dependencies holds fastapi.params.Depends objects;
            # the callable lives on .dependency (Depends itself is a
            # function, so isinstance() is not usable here).
            deps = [
                getattr(d, "dependency", None) for d in controller.router.dependencies
            ]
            self.assertIn(verify_token, deps, controller.__name__)


if __name__ == "__main__":
    unittest.main()
