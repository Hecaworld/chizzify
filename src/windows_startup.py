"""Native Windows Task Scheduler definitions and verification."""

import ntpath
import subprocess
import xml.etree.ElementTree as ET

NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"

ET.register_namespace("", NS)


def tag(name):
    return "{" + NS + "}" + name


def add(parent, name, value=None, **attrs):
    element = ET.SubElement(parent, tag(name), attrs)

    if value is not None:
        element.text = str(value)

    return element


def task_xml(executable, scheduler, root, user_sid,
             before_login=False):

    """Build a least-privilege Windows scheduled task."""

    if not valid_sid(user_sid):
        raise ValueError("Invalid Windows user identity.")

    if user_sid in (
        "S-1-5-18",
        "S-1-5-19",
        "S-1-5-20"
    ):
        raise ValueError(
            "System service accounts are not supported."
        )

    for path in (executable, scheduler, root):
        if not ntpath.isabs(path):
            raise ValueError(
                "Scheduled task paths must be absolute."
            )

    task = ET.Element(tag("Task"), version="1.2")

    registration = add(task, "RegistrationInfo")

    add(
        registration,
        "Description",
        "Chizzify folder-specific automatic scheduler."
    )

    triggers = add(task, "Triggers")

    trigger = add(
        triggers,
        "BootTrigger" if before_login else "LogonTrigger"
    )

    repetition = add(trigger, "Repetition")

    add(repetition, "Interval", "PT5M")
    add(repetition, "StopAtDurationEnd", "false")
    add(trigger, "Enabled", "true")

    if not before_login:
        add(trigger, "UserId", user_sid)

    principals = add(task, "Principals")

    principal = add(
        principals,
        "Principal",
        id="ChizzifyUser"
    )

    add(principal, "UserId", user_sid)

    add(
        principal,
        "LogonType",
        "Password" if before_login else "InteractiveToken"
    )

    add(principal, "RunLevel", "LeastPrivilege")

    settings = add(task, "Settings")

    add(settings, "MultipleInstancesPolicy", "IgnoreNew")
    add(settings, "DisallowStartIfOnBatteries", "false")
    add(settings, "StopIfGoingOnBatteries", "false")
    add(settings, "AllowHardTerminate", "false")
    add(settings, "StartWhenAvailable", "true")
    add(settings, "RunOnlyIfNetworkAvailable", "false")
    add(settings, "AllowStartOnDemand", "true")
    add(settings, "Enabled", "true")
    add(settings, "Hidden", "false")
    add(settings, "RunOnlyIfIdle", "false")
    add(settings, "WakeToRun", "false")
    add(settings, "ExecutionTimeLimit", "PT0S")

    actions = add(
        task,
        "Actions",
        Context="ChizzifyUser"
    )

    action = add(actions, "Exec")

    add(action, "Command", executable)

    add(
        action,
        "Arguments",
        subprocess.list2cmdline([scheduler, "tick"])
    )

    add(action, "WorkingDirectory", root)

    return ET.tostring(
        task,
        encoding="unicode"
    )


def valid_sid(value):
    import re

    return (
        isinstance(value, str)
        and re.fullmatch(
            r"S-1-\d+(?:-\d+){1,15}",
            value
        ) is not None
    )


def same_path(first, second):
    return (
        ntpath.normcase(ntpath.normpath(first))
        == ntpath.normcase(ntpath.normpath(second))
    )


def verify_task(xml, executable, scheduler, root, user_sid):

    """Inspect an existing task without changing it."""

    if not valid_sid(user_sid) or user_sid in (
        "S-1-5-18", "S-1-5-19", "S-1-5-20"
    ):
        raise ValueError("Invalid Windows user identity.")

    try:
        task = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError(
            "Invalid scheduled task XML."
        ) from exc

    def elements(path):
        return task.findall(path, {"t": NS})

    def value(path):
        return task.findtext(
            path, default="", namespaces={"t": NS}
        )

    if task.tag != tag("Task"):
        raise ValueError("Unexpected task definition.")

    actions = elements("t:Actions/*")

    if len(actions) != 1 or actions[0].tag != tag("Exec"):
        raise ValueError("Unexpected scheduled task actions.")

    if not same_path(
        value("t:Actions/t:Exec/t:Command"),
        executable
    ):
        raise ValueError("Task executable mismatch.")

    expected = subprocess.list2cmdline(
        [scheduler, "tick"]
    )

    if value("t:Actions/t:Exec/t:Arguments") != expected:
        raise ValueError("Task arguments mismatch.")

    if not same_path(
        value("t:Actions/t:Exec/t:WorkingDirectory"),
        root
    ):
        raise ValueError("Task working directory mismatch.")

    principals = elements("t:Principals/*")

    if len(principals) != 1:
        raise ValueError("Unexpected task principals.")

    principal = "t:Principals/t:Principal/"

    if value(principal + "t:UserId").upper() != user_sid.upper():
        raise ValueError("Task user identity mismatch.")

    if value(principal + "t:RunLevel") != "LeastPrivilege":
        raise ValueError("Unexpected task privilege level.")

    triggers = elements("t:Triggers/*")

    if len(triggers) != 1:
        raise ValueError("Unexpected task triggers.")

    trigger = triggers[0]

    if trigger.tag == tag("LogonTrigger"):
        mode = "login"

        if value(principal + "t:LogonType") != "InteractiveToken":
            raise ValueError("Unexpected login authentication.")

        if trigger.findtext(tag("UserId")) != user_sid:
            raise ValueError("Login trigger user mismatch.")

    elif trigger.tag == tag("BootTrigger"):
        mode = "boot"

        if value(principal + "t:LogonType") != "Password":
            raise ValueError("Unexpected boot authentication.")

    else:
        raise ValueError("Unsupported startup trigger.")

    repetition = trigger.find(tag("Repetition"))

    if repetition is None:
        raise ValueError("Missing periodic repetition.")

    if repetition.findtext(tag("Interval")) != "PT5M":
        raise ValueError("Unexpected scheduling interval.")

    if repetition.findtext(tag("Duration")):
        raise ValueError("Unexpected repetition duration.")

    if trigger.findtext(tag("EndBoundary")):
        raise ValueError("Unexpected trigger expiration.")

    if value(
        "t:Settings/t:MultipleInstancesPolicy"
    ) != "IgnoreNew":
        raise ValueError("Unexpected task overlap policy.")

    enabled = (
        value("t:Settings/t:Enabled").lower() != "false"
        and trigger.findtext(
            tag("Enabled"), "true"
        ).lower() != "false"
    )

    return {
        "startup_enabled": enabled,
        "before_login": enabled and mode == "boot",
        "linger": None,
        "startup_mode": mode if enabled else "disabled",
        "startup_detail": (
            "Configured for Windows "
            + ("boot startup." if mode == "boot"
               else "user login startup.")
            if enabled else
            "Automatic startup is disabled."
        )
    }
