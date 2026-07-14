#!/usr/bin/env python3
"""Print the Claude Code settings.json `hooks` block for this capture wrapper.

This script only prints — it never edits a live settings.json. Merge the
printed object into the `hooks` key of the target settings.json yourself
(or hand it to the update-config skill) after reviewing it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from subagent_observability.adapters.claude_hooks import settings_json_snippet  # noqa: E402

if __name__ == "__main__":
    print(json.dumps({"hooks": settings_json_snippet()}, indent=2))
