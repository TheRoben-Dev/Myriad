"""Every problem and notice the backend can report needs a text in the interface."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
TEXTS = json.loads((ROOT.parent / "app/src/locales/en.json").read_text(encoding="utf-8"))


def test_every_code_has_a_text():
    source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "myriad").rglob("*.py"))
    problems = set(re.findall(r'ModelError\(\s*"(\w+)"', source))
    problems |= {"disk_full", "disk_error", "too_big", "out_of_memory"}  # chosen at run time
    # Reasons why a file could not be read.
    reading = "\n".join(
        p.read_text(encoding="utf-8") for p in (ROOT / "myriad/files").rglob("*.py")
    )
    problems |= set(re.findall(r'"error": "(\w+)"', reading))
    problems |= {"file_empty", "file_locked", "file_broken", "no_text", "no_image_reader"}
    problems |= {"interrupted"}
    assert len(problems) > 15
    assert problems <= TEXTS["problems"].keys()

    notices = set(re.findall(r'\{\s*"code": "(\w+)"', source)) | {"idle", "low_memory"}
    assert notices == TEXTS["models"]["notice"].keys()
