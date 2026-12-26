"""The assistant's Mac capture command launches the exact installed app bundle."""
import json
import re

import pytest

from annotshot.agent_settings import Launcher
from annotshot.agent_skills import SkillError, render


def argument_arrays(skill):
    return [json.loads(array) for array in re.findall(r"```json\n(\[.*?\])\n```", skill)]


def test_only_capture_uses_launch_services_and_the_exact_bundle():
    bundle = "/Applications/My Apps/O’Brien's Editor.app"
    exe = bundle + "/Contents/MacOS/Annotshot"
    skill = render(Launcher("mac-bundle", (exe,)), "0.4.7", windows=False)
    job = "/path/to/folder/job.json"
    assert argument_arrays(skill) == [
        [exe, "--agent", job],
        ["/usr/bin/open", "-n", "-W", "-a", bundle, "--args", "--agent", job],
    ]
    assert "For capture, use the Mac command" in skill
    assert "Keep the caller’s environment" in skill
    assert "command exits without a receipt, stop waiting" in skill


def test_mac_capture_cannot_open_an_unidentified_bundle():
    with pytest.raises(SkillError):
        render(Launcher("mac-bundle", ("/opt/editor/Contents/MacOS/Annotshot",)),
               "0.4.7", windows=False)


def test_source_install_keeps_its_own_command_for_all_actions():
    launcher = Launcher("source", ("/venv/bin/python", "-m", "annotshot"), "/src")
    skill = render(launcher, "0.4.7", windows=False)
    assert argument_arrays(skill) == [[*launcher.argv, "--agent", "/path/to/folder/job.json"]]
    assert "/usr/bin/open" not in skill
