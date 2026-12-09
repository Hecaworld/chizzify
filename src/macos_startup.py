"""Least-privilege macOS boot scheduler definitions."""

import os
import plistlib
import re


def validate_identity(username, uid):
    if not isinstance(username, str):
        raise ValueError("Invalid macOS account.")

    if not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_.-]{0,63}",
        username
    ):
        raise ValueError("Invalid macOS account.")

    if username.lower() == "root":
        raise ValueError("Root execution is prohibited.")

    if type(uid) is not int or uid < 500:
        raise ValueError(
            "A regular macOS user account is required."
        )


def daemon_label(agent_name):
    if not isinstance(agent_name, str):
        raise ValueError("Invalid LaunchAgent label.")

    if not re.fullmatch(
        r"com\.chizzify\.tick_[A-Za-z0-9][A-Za-z0-9_.-]{0,47}",
        agent_name
    ):
        raise ValueError("Invalid LaunchAgent label.")

    return agent_name + ".boot"


def daemon_definition(
    agent_name,
    executable,
    scheduler,
    root,
    username,
    uid,
    home
):
    validate_identity(username, uid)

    label = daemon_label(agent_name)

    for path in (
        executable,
        scheduler,
        root,
        home
    ):
        if not isinstance(path, str):
            raise ValueError("Invalid scheduler path.")

        if not os.path.isabs(path):
            raise ValueError(
                "Absolute scheduler paths are required."
            )

        if "\x00" in path:
            raise ValueError("Invalid scheduler path.")

    if os.path.normpath(root) == "/":
        raise ValueError(
            "The filesystem root is not an installation."
        )

    return {
        "Label": label,
        "UserName": username,
        "ProgramArguments": [
            executable,
            scheduler,
            "tick"
        ],
        "WorkingDirectory": root,
        "RunAtLoad": True,
        "StartInterval": 300,
        "ProcessType": "Background",
        "EnvironmentVariables": {
            "HOME": home,
            "USER": username,
            "LOGNAME": username,
            "PATH": (
                "/opt/homebrew/bin:"
                "/usr/local/bin:"
                "/usr/bin:/bin:/usr/sbin:/sbin"
            )
        }
    }


def daemon_plist(
    agent_name,
    executable,
    scheduler,
    root,
    username,
    uid,
    home
):
    return plistlib.dumps(
        daemon_definition(
            agent_name,
            executable,
            scheduler,
            root,
            username,
            uid,
            home
        ),
        fmt=plistlib.FMT_XML
    )


def verify_daemon(
    content,
    agent_name,
    executable,
    scheduler,
    root,
    username,
    uid,
    home
):
    """Reject modified or unexpectedly privileged definitions."""

    expected = daemon_definition(
        agent_name,
        executable,
        scheduler,
        root,
        username,
        uid,
        home
    )

    try:
        actual = plistlib.loads(content)
    except (
        ValueError,
        TypeError,
        plistlib.InvalidFileException
    ) as exc:
        raise ValueError(
            "Invalid LaunchDaemon definition."
        ) from exc

    if not isinstance(actual, dict):
        raise ValueError(
            "Unexpected LaunchDaemon definition."
        )

    if actual != expected:
        raise ValueError(
            "LaunchDaemon configuration mismatch. "
            "Startup changes refused."
        )

    return {
        "label": expected["Label"],
        "username": username,
        "uid": uid,
        "interval": 300,
        "definition_verified": True
    }
