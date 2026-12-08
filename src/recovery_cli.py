"""Chizzify controlled publication recovery command."""

import argparse
import re
import json
import sys

import envload
import publish_lookup
import publish_resume
import publish_reconcile


def build_parser():
    parser = argparse.ArgumentParser(
        description="Chizzify publication recovery"
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True
    )

    descriptions = {
        "inspect": "Inspect an existing publication attempt",
        "preview": "Review an existing Instagram container",
        "publish": "Publish an explicitly approved container",
        "reconcile": "Verify and reconcile published media",
    }

    for command, description in descriptions.items():
        sub = commands.add_parser(
            command,
            help=description,
            description=description
        )

        sub.add_argument(
            "--video",
            required=True,
            help="Path to the original video"
        )

        sub.add_argument(
            "--destination",
            required=True,
            help="Saved destination identifier"
        )

        if command == "inspect":
            sub.add_argument(
                "--remote",
                action="store_true",
                help="Verify remote status using read-only requests"
            )

        if command == "publish":
            sub.add_argument(
                "--approval-id",
                required=True,
                help="Identifier returned by the recovery preview"
            )

            sub.add_argument(
                "--confirm",
                required=True,
                choices=["PUBLISH"],
                help="Explicit publication confirmation"
            )

        if command == "reconcile":
            sub.add_argument(
                "--approval-id",
                help="Identifier returned by reconciliation preview"
            )

            sub.add_argument(
                "--confirm",
                choices=["RECONCILE"],
                help="Approve updating the local publication record"
            )

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "reconcile":
        if args.confirm == "RECONCILE":
            if (
                not isinstance(args.approval_id, str)
                or not re.fullmatch(
                    r"[0-9a-f]{64}", args.approval_id
                )
            ):
                parser.error(
                    "Reconciliation requires a valid "
                    "--approval-id from a fresh preview."
                )

        elif args.approval_id is not None:
            parser.error(
                "--approval-id requires --confirm RECONCILE."
            )

    try:
        envload.init()

        if args.command == "inspect":
            result = publish_lookup.inspect(
                args.video,
                args.destination,
                remote=args.remote
            )

        elif args.command == "preview":
            result = publish_resume.resume(
                args.video,
                args.destination
            )

        elif args.command == "publish":
            result = publish_resume.resume(
                args.video,
                args.destination,
                approved=args.confirm == "PUBLISH",
                approval_id=args.approval_id
            )

        elif args.command == "reconcile":
            if args.confirm == "RECONCILE":
                result = publish_reconcile.reconcile(
                    args.video,
                    args.destination,
                    approved=True,
                    approval_id=args.approval_id
                )
            else:
                result = publish_reconcile.reconcile(
                    args.video,
                    args.destination,
                    approved=False
                )

        else:
            return 2

        print(json.dumps(
            result,
            indent=2,
            ensure_ascii=False
        ))

        return 0 if result.get("ok") is True else 1

    except Exception:
        print(json.dumps({
            "ok": False,
            "detail": (
                "Recovery command failed. "
                "Inspect the saved attempt before continuing."
            ),
            "automatic_retry": False
        }, indent=2))

        return 1


if __name__ == "__main__":
    sys.exit(main())
