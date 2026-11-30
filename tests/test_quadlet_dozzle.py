"""The settings that keep Dozzle a plain log viewer.

Dozzle holds the Podman API socket. It must stay the exact image that was
checked, must not offer container control or a shell, and must not open its
own setup wizard on every start.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

QUADLETS = Path(__file__).resolve().parent.parent / "quadlets"
QUADLET = QUADLETS / "logging" / "logging-dozzle.container"
PINNED_IMAGE = re.compile(
    r"^docker\.io/amir20/dozzle:v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}$"
)


def _settings(key: str) -> list[str]:
    prefix = f"{key}="
    return [
        line.removeprefix(prefix)
        for line in QUADLET.read_text(encoding="utf-8").splitlines()
        if line.startswith(prefix)
    ]


def _environment() -> dict[str, str]:
    return dict(entry.split("=", 1) for entry in _settings("Environment"))


def test_the_image_is_pinned_by_tag_and_digest() -> None:
    images = _settings("Image")

    assert len(images) == 1
    assert PINNED_IMAGE.match(images[0]), images[0]


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("DOZZLE_DISABLE_SETUP_WIZARD", "true"),
        ("DOZZLE_ENABLE_ACTIONS", "false"),
        ("DOZZLE_ENABLE_SHELL", "false"),
        ("DOZZLE_RELEASE_CHECK_MODE", "manual"),
        ("DOZZLE_IMAGE_CHECK_MODE", "off"),
        ("DOZZLE_NO_ANALYTICS", "true"),
        ("DOZZLE_BASE", "/logging/dozzle"),
    ],
)
def test_dozzle_stays_a_read_only_viewer(variable: str, value: str) -> None:
    assert _environment().get(variable) == value


def test_nothing_is_written_outside_the_temporary_directory() -> None:
    assert _settings("ReadOnly") == ["true"]
    assert _settings("Mount") == ["type=tmpfs,target=/tmp"]
    assert not any(":/data" in volume for volume in _settings("Volume"))
