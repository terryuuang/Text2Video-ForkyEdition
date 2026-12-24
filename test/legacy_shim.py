"""Re-install the moviepy-based `app.services.utils.video_effects` module that
the pre-rewrite video.py imports, so the legacy benchmark baseline still runs
after this fork dropped moviepy from the runtime. Requires `moviepy` installed.
"""

import sys
import types

from moviepy import vfx


def install() -> None:
    if "app.services.utils.video_effects" in sys.modules:
        return
    pkg = sys.modules.get("app.services.utils") or types.ModuleType("app.services.utils")
    pkg.__path__ = []  # mark as package so submodule imports resolve
    sys.modules["app.services.utils"] = pkg
    ve = types.ModuleType("app.services.utils.video_effects")
    ve.fadein_transition = lambda clip, t: clip.with_effects([vfx.FadeIn(t)])
    ve.fadeout_transition = lambda clip, t: clip.with_effects([vfx.FadeOut(t)])
    ve.slidein_transition = lambda clip, t, side: clip.with_effects([vfx.SlideIn(t, side)])
    ve.slideout_transition = lambda clip, t, side: clip.with_effects([vfx.SlideOut(t, side)])
    sys.modules["app.services.utils.video_effects"] = ve
