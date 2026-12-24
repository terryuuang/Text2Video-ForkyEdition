"""End-to-end task tests. The full pipeline test needs Edge TTS, so it is
opt-in via MPT_TEST_NETWORK=1; the script-only path is always runnable."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.models import const
from app.models.schema import MaterialInfo, VideoParams
from app.services import state as sm
from app.services import task as tm

resources_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources")

SCRIPT = (
    "金錢不僅是交換媒介，更是社會資源的分配工具。"
    "它能滿足基本生存需求，例如食物和住房。"
    "但金錢無法直接購買幸福、健康與真誠的人際關係。"
)


class TestTaskService(unittest.TestCase):
    def test_stop_at_script_needs_no_network(self):
        task_id = "test-stop-at-script"
        params = VideoParams(video_subject="金錢的作用", video_script=SCRIPT)
        result = tm.start(task_id=task_id, params=params, stop_at="script")
        self.assertEqual(result, {"script": SCRIPT})
        self.assertEqual(sm.state.get_task(task_id)["state"], const.TASK_STATE_COMPLETE)

    def test_local_source_without_materials_fails_cleanly(self):
        task_id = "test-no-materials"
        params = VideoParams(
            video_subject="x",
            video_script=SCRIPT,
            video_source="local",
            voice_name="siliconflow:none:none",  # offline-safe failure
        )
        result = tm.start(task_id=task_id, params=params)
        self.assertIsNone(result)
        self.assertEqual(sm.state.get_task(task_id)["state"], const.TASK_STATE_FAILED)


@unittest.skipUnless(
    os.environ.get("MPT_TEST_NETWORK") == "1", "set MPT_TEST_NETWORK=1 to run full pipeline"
)
class TestFullPipeline(unittest.TestCase):
    def test_task_local_materials(self):
        task_id = "00000000-0000-0000-0000-000000000000"
        materials = [
            MaterialInfo(provider="local", url=os.path.join(resources_dir, f"{i}.png"), duration=0)
            for i in (1, 2, 3)
        ]
        params = VideoParams(
            video_subject="金錢的作用",
            video_script=SCRIPT,
            video_terms="money, wealth, society",
            video_clip_duration=3,
            video_source="local",
            video_materials=materials,
            voice_name="zh-TW-HsiaoChenNeural-Female",
        )
        result = tm.start(task_id=task_id, params=params)
        self.assertIsNotNone(result)
        self.assertIn("videos", result)


if __name__ == "__main__":
    unittest.main()
