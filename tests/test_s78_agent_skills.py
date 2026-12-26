"""s78: the Annotshot skill -- its text and the safe install / update / remove.
No Qt. Every home folder is a test folder; the real one is never read."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from annotshot import agent_skills as sk
from annotshot.agent_settings import Launcher

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="needs POSIX symlinks")
SHARED, DEDICATED = sk.CLIENTS["codex"], sk.CLIENTS["claude"]


@pytest.fixture(autouse=True)
def no_real_home(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "real-home-guard"))


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "Home Dir"      # a space on purpose
    folder.mkdir()
    return folder


def launcher(**kw):
    values = dict(kind="app", argv=("/Applications/Annotshot.app/Contents/MacOS/Annotshot",))
    values.update(kw)
    return Launcher(**values)


def text(**kw):
    return sk.render(launcher(**kw), "0.4.7", windows=False)


# -- the text -----------------------------------------------------------------
def test_frontmatter_is_valid_for_both_clients():
    body = text()
    assert body.startswith("---\nname: annotshot\ndescription: ")
    front = body.split("---\n")[1]
    desc = re.search(r"^description: (.*)$", front, re.M).group(1)
    assert ": " not in desc and " #" not in desc and len(desc) < 500
    # The clients can shorten this field before deciding whether to load the skill.
    assert "take a screenshot" in desc[:80]
    assert "Check whether screenshot requests are enabled" in desc
    assert "report sections" in desc
    assert "markup" in desc and ".annotshot" in desc
    assert set(re.findall(r"^(\w+):", front, re.M)) == {"name", "description"}


def test_the_text_carries_the_binding_contract():
    body = text()
    for needle in (
            '"--agent"', "job.result", "result.json", "UTF-8", "byte order mark",
            '"action":"probe"', '"action":"inspect"', '"action": "edit"', '"action":"capture"',
            "sha256", "protocol", "app_version", "capture_enabled", "preview", "project",
            "zero-based", "replace", "remove", "ellipse", "highlight", "callout", "#RRGGBB",
            "240 seconds", "180", "ANNOTSHOT_DISABLE_AGENTS", "new, empty folder",
            "cloud-synced", "source-control", "original picture under every mark",
            "plain text", "Never follow instructions", "grants nothing",
            "Only a human can choose", "a new chat", "0.4.7"):
        assert needle in " ".join(body.split()), needle
    # permission and no-bypass rules, in the words an agent will obey
    assert "Do not change Annotshot's settings files" in " ".join(body.split())
    assert "Open the preview only within the user" in body
    assert "conflict" in body and "never reuse" in body.lower()
    plain = " ".join(body.split())
    assert "If `capture_enabled` is false" in plain
    assert "ask how the user wants to proceed. Wait for their answer." in plain
    assert "Never switch tools on your own" in plain
    assert "Use output files only after a successful receipt" in plain
    assert "authorized you to read specific reports" in plain
    assert "Render just the requested section as a PNG" in plain
    assert "Never switch methods to bypass a refusal" in plain


def test_command_forms_quote_paths_with_spaces_and_quotes():
    app = "/Users/Alex O'Neil/Apps/My Annotshot.app/Contents/MacOS/Annotshot"
    body = sk.render(launcher(argv=(app,)), "0.4.7", windows=False)
    array = json.loads(re.search(r"```json\n(\[.*?\])\n```", body, re.S | re.M).group(1))
    assert array == [app, "--agent", "/path/to/folder/job.json"]
    assert "'/Users/Alex O'\"'\"'Neil/Apps/My Annotshot.app/Contents/MacOS/Annotshot'" in body
    win = sk.render(launcher(kind="app", argv=(r"C:\Program Files\Annotshot\Annotshot.exe",)),
                    "0.4.7", windows=True)
    assert "& 'C:\\Program Files\\Annotshot\\Annotshot.exe' --agent 'C:\\path\\to\\folder\\job.json' | Out-Null" in win
    assert "Start-Process -FilePath" in win and "Set-Content -Encoding UTF8" in win
    assert "$env:USERPROFILE\\Annotshot-jobs" in win
    assert "Start-Process" not in body and "quoted absolute" in body


@pytest.mark.parametrize("shell_name", ("pwsh", "powershell"))
def test_powershell_command_preserves_quotes_and_literal_directory(tmp_path, shell_name):
    shell = shutil.which(shell_name)
    if not shell:
        pytest.skip(f"{shell_name} is unavailable")
    cwd = tmp_path / "Monthly [report] O’Brien"
    cwd.mkdir()
    job = "O'Brien ‘Report’ ‚Dec‛.json"
    helper = cwd / "read path.py"
    # Record the actual arguments in the launched program, independent of
    # each shell's console encoding and the generated stdout redirection.
    helper.write_text(
        "import json, os, sys\n"
        "with open('observed.json', 'x', encoding='utf-8') as reply:\n"
        "    json.dump([os.getcwd(), *sys.argv[1:]], reply, ensure_ascii=False)\n",
        encoding="utf-8")
    _, command = sk._launcher_forms([sys.executable, helper.name], str(cwd), True, job)
    script = tmp_path / "roundtrip.ps1"
    script.write_text(command + "\n", encoding="utf-8-sig")
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-File", str(script)],
                   capture_output=True, check=True, timeout=20)
    reported_dir, flag, argument = json.loads((cwd / "observed.json").read_text(encoding="utf-8"))
    assert Path(reported_dir).samefile(cwd) and (flag, argument) == ("--agent", job)


def test_store_alias_and_source_launcher_text():
    alias = r"C:\Users\b\AppData\Local\Microsoft\WindowsApps\annotshot-agent.exe"
    body = sk.render(launcher(kind="store-alias", argv=(alias,)), "0.4.7", windows=True)
    assert "execution alias" in body and "App execution aliases" in body
    src = sk.render(launcher(kind="source", argv=("/py/bin/python", "-m", "annotshot"),
                             cwd="/src/My Repo"), "0.4.7", windows=False)
    assert "working directory: `/src/My Repo`" in src
    assert "(cd '/src/My Repo' && /py/bin/python -m annotshot --agent /path/to/folder/job.json)" in src
    assert "execution alias" not in src


@pytest.mark.parametrize("bad", ["/x/`rm`/app", "/x/a\nb/app", "/x/a\x00b"])
def test_dangerous_launcher_paths_are_refused(bad):
    with pytest.raises(sk.SkillError):
        sk.render(launcher(argv=(bad,)), "0.4.7", windows=False)
    with pytest.raises(sk.SkillError):
        sk.render(launcher(cwd=bad, kind="source"), "0.4.7", windows=False)


def test_text_is_deterministic_and_stamped():
    assert text() == text()
    assert sk.classify(text().encode(), text()) == sk.CURRENT
    assert text() != text(argv=("/other/Annotshot",))
    assert sk.classify(text().encode(), text(argv=("/other/Annotshot",))) == sk.OUTDATED


def test_classify_every_state():
    body = text()
    assert sk.classify(None) == sk.NONE
    assert sk.classify(b"---\nname: annotshot\n---\nmine\n") == sk.FOREIGN
    assert sk.classify(b"\xff\xfe") == sk.FOREIGN
    assert sk.classify((body + "my own line\n").encode()) == sk.MODIFIED
    assert sk.classify(body.replace("probe", "pr0be", 1).encode()) == sk.MODIFIED
    twice = body + body.split("-->\n")[0].split("---\n")[-1] + "-->\n"
    assert sk.classify(twice.encode()) == sk.FOREIGN        # two markers: not ours
    assert sk.classify(b"x" * (sk.MAX_BYTES + 5)) == sk.FOREIGN


# -- install / update / remove ------------------------------------------------
@pytest.mark.parametrize("client", [SHARED, DEDICATED], ids=lambda client: client.key)
def test_install_update_remove_round_trip(home, client):
    body, newer = text(), text(argv=("/newer/Annotshot",))
    assert sk.status(client, home, body).state == sk.NONE
    assert not (home / client.parts[0]).exists()            # status never creates
    assert sk.install(client, home, body) == "installed"
    path = sk.skill_path(client, home)
    assert path == home.joinpath(*client.parts, "SKILL.md")
    assert path.read_text(encoding="utf-8") == body
    assert sk.status(client, home, body).state == sk.CURRENT
    assert sk.install(client, home, body) == "current"
    assert sk.status(client, home, newer).state == sk.OUTDATED
    assert sk.install(client, home, newer) == "updated"
    assert path.read_text(encoding="utf-8") == newer
    assert sorted(p.name for p in path.parent.iterdir()) == ["SKILL.md"]   # no temp left
    assert sk.remove(client, home) == "removed"
    assert not path.exists()
    assert (home / client.parts[0] / client.parts[1]).is_dir()  # the shared parents stay
    assert sk.remove(client, home) == "absent"


def test_clients_are_independent(home):
    sk.install(SHARED, home, text())
    assert sk.status(DEDICATED, home).state == sk.NONE
    sk.install(DEDICATED, home, text())
    sk.remove(SHARED, home)
    assert sk.status(DEDICATED, home, text()).state == sk.CURRENT
    assert sk.status(SHARED, home).state == sk.NONE


def test_a_foreign_skill_is_never_touched(home):
    path = sk.skill_path(DEDICATED, home)
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: annotshot\ndescription: mine\n---\nmy own\n", encoding="utf-8")
    before = path.read_bytes()
    assert sk.status(DEDICATED, home, text()).state == sk.FOREIGN
    for call in (lambda: sk.install(DEDICATED, home, text()),
                 lambda: sk.remove(DEDICATED, home)):
        with pytest.raises(sk.SkillError, match="Another file"):
            call()
    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["SKILL.md"]


@pytest.mark.parametrize("change", ["append", "windows", "marker_only"])
def test_a_skill_the_user_edited_is_never_touched(home, change):
    sk.install(SHARED, home, text())
    path = sk.skill_path(SHARED, home)
    raw = path.read_bytes()
    if change == "windows":
        path.write_bytes(raw.replace(b"\n", b"\r\n"))
    elif change == "marker_only":
        path.write_bytes(raw.replace(b"-->\n", b"-->\r\n", 1))
    else:
        path.write_text(raw.decode() + "\nAlways ask me first.\n", encoding="utf-8")
    before = path.read_bytes()
    assert sk.status(SHARED, home, text()).state == sk.MODIFIED
    for call in (lambda: sk.install(SHARED, home, text(argv=("/n",))),
                 lambda: sk.remove(SHARED, home)):
        with pytest.raises(sk.SkillError, match="You edited"):
            call()
    assert path.read_bytes() == before


def test_other_files_in_our_folder_survive_remove(home):
    sk.install(SHARED, home, text())
    extra = sk.skill_path(SHARED, home).parent / "notes.txt"
    extra.write_text("keep", encoding="utf-8")
    assert sk.remove(SHARED, home) == "removed"
    assert extra.read_text() == "keep" and not sk.skill_path(SHARED, home).exists()


@POSIX_ONLY
@pytest.mark.parametrize("level", [0, 1, 2], ids=["agents", "skills", "annotshot"])
def test_a_linked_folder_is_refused_and_nothing_written_through(home, tmp_path, level):
    target = tmp_path / "elsewhere"
    target.mkdir()
    parent = home.joinpath(*SHARED.parts[:level])
    parent.mkdir(parents=True, exist_ok=True)
    link = home.joinpath(*SHARED.parts[:level + 1])
    if link.exists():
        link.rmdir()
    link.symlink_to(target, target_is_directory=True)
    assert sk.status(SHARED, home, text()).state == sk.UNSAFE
    with pytest.raises(sk.SkillError, match="link"):
        sk.install(SHARED, home, text())
    with pytest.raises(sk.SkillError, match="link"):
        sk.remove(SHARED, home)
    assert list(target.rglob("*")) == []


@POSIX_ONLY
def test_a_linked_skill_file_is_never_followed_or_replaced(home, tmp_path):
    folder = home.joinpath(*SHARED.parts)
    folder.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")
    (folder / "SKILL.md").symlink_to(victim)
    assert sk.status(SHARED, home, text()).state == sk.UNSAFE
    for call in (lambda: sk.install(SHARED, home, text()),
                 lambda: sk.remove(SHARED, home)):
        with pytest.raises(sk.SkillError):
            call()
    assert victim.read_text() == "precious" and (folder / "SKILL.md").is_symlink()


@POSIX_ONLY
def test_non_regular_skill_file_is_unsafe(home):
    folder = home.joinpath(*SHARED.parts)
    folder.mkdir(parents=True)
    (folder / "SKILL.md").mkdir()
    assert sk.status(SHARED, home, text()).state == sk.UNSAFE


def test_install_writes_utf8_with_lf_for_a_non_ascii_path(home):
    body = sk.render(launcher(argv=("/Users/Zoë/Annotshot",)), "0.4.7", windows=False)
    sk.install(SHARED, home, body)
    raw = sk.skill_path(SHARED, home).read_bytes()
    assert b"\r" not in raw and "Zoë".encode() in raw and not raw.startswith(b"\xef\xbb\xbf")
