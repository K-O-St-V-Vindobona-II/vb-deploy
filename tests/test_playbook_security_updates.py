"""When setup_vps.yml lets the host restart after a security update.

A fix in the kernel or libc only protects after a restart, and that restart
must neither cut off a scheduled job nor depend on the clock of the image the
provider delivered. The values live in the playbook, so the tests read it the
way Ansible does and let apt itself parse the written file.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PLAYBOOK = ROOT / "playbooks" / "setup_vps.yml"
SITE_TEMPLATES = ROOT / "site-template"
DEBIAN_UPDATES_TASK = "Enable unattended security updates (Debian)"
TIMEZONE_TASK = "Set the host timezone to the one of the scheduled jobs"
APT_SETTING = re.compile(r'^(?P<key>[\w:-]+) "(?P<value>[^"]*)";$')
BACKUP_HOUR = re.compile(r"^BACKUP_HOUR=(\d+)$", re.MULTILINE)
# The nightly image update runs shortly after midnight, the security updates
# arrive from 06:00 on; a restart belongs in between.
EARLIEST_RESTART_HOUR = 1
LATEST_RESTART_HOUR = 5


def _task(name: str) -> dict[str, Any]:
    plays = yaml.safe_load(PLAYBOOK.read_text(encoding="utf-8"))
    return next(task for task in plays[0]["tasks"] if task.get("name") == name)


def _restart_file() -> dict[str, Any]:
    block = _task(DEBIAN_UPDATES_TASK)["block"]
    return next(
        step["ansible.builtin.copy"]
        for step in block
        if "automatic-reboot" in step.get("ansible.builtin.copy", {}).get("dest", "")
    )


def _restart_settings() -> dict[str, str]:
    lines = _restart_file()["content"].splitlines()
    matches = [APT_SETTING.match(line) for line in lines]
    assert all(matches), f"not in apt syntax: {lines}"
    return {match["key"]: match["value"] for match in matches if match}


def _backup_hours() -> set[int]:
    templates = sorted(SITE_TEMPLATES.glob("*/secrets/vb-api.env.j2.example"))
    assert templates, "no vb-api environment template found"
    hours = {
        int(match[1])
        for template in templates
        if (match := BACKUP_HOUR.search(template.read_text(encoding="utf-8")))
    }
    assert hours, "no template sets BACKUP_HOUR"
    return hours


def test_the_settings_win_over_the_debian_defaults() -> None:
    destination = Path(_restart_file()["dest"])

    assert destination.parent == Path("/etc/apt/apt.conf.d")
    assert destination.name > "50unattended-upgrades"


def test_the_host_restarts_after_an_update_even_with_a_session_open() -> None:
    settings = _restart_settings()

    assert settings["Unattended-Upgrade::Automatic-Reboot"] == "true"
    assert settings["Unattended-Upgrade::Automatic-Reboot-WithUsers"] == "true"


def test_the_restart_cuts_off_neither_backup_nor_downsync() -> None:
    hour, minute = map(
        int, _restart_settings()["Unattended-Upgrade::Automatic-Reboot-Time"].split(":")
    )
    busy_hours = {busy for backup in _backup_hours() for busy in (backup, backup + 1)}

    assert 0 <= minute < 60
    assert EARLIEST_RESTART_HOUR <= hour <= LATEST_RESTART_HOUR
    assert hour not in busy_hours


def test_the_restart_time_is_read_in_the_timezone_of_the_jobs() -> None:
    playbook_tasks = [
        task["name"]
        for task in yaml.safe_load(PLAYBOOK.read_text(encoding="utf-8"))[0]["tasks"]
    ]

    assert _task(TIMEZONE_TASK)["community.general.timezone"] == {
        "name": "Europe/Vienna"
    }
    assert playbook_tasks.index(TIMEZONE_TASK) < playbook_tasks.index(
        DEBIAN_UPDATES_TASK
    )


@pytest.mark.skipif(shutil.which("apt-config") is None, reason="apt is not installed")
def test_apt_reads_the_settings_as_written(tmp_path: Path) -> None:
    settings_file = tmp_path / "60automatic-reboot"
    settings_file.write_text(_restart_file()["content"], encoding="utf-8")

    result = subprocess.run(
        ["apt-config", "-c", str(settings_file), "dump", "Unattended-Upgrade"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    for key, value in _restart_settings().items():
        assert f'{key} "{value}";' in result.stdout
