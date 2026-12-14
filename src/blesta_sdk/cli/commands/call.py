# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""``blesta call`` subcommand — invoke a single Blesta API method."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from blesta_sdk.cli.formatters import _build_cli_client

if TYPE_CHECKING:
    import argparse

logger = logging.getLogger(__name__)


def add_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the ``call`` subcommand on *subparsers*.

    :param subparsers: Subparser action from the parent parser.
    """
    p = subparsers.add_parser(
        "call",
        help="Call a single Blesta API method",
        description="Invoke model/method and print JSON response to stdout.",
    )
    p.add_argument("model", help="Blesta API model (e.g., clients)")
    p.add_argument("method", help="Blesta API method (e.g., getList)")
    p.add_argument(
        "--action",
        type=str.upper,
        choices=["GET", "POST", "PUT", "DELETE"],
        default=None,
        help="HTTP method override. Inferred from schema if omitted.",
    )
    p.add_argument(
        "--param",
        dest="params",
        nargs="*",
        metavar="KEY=VALUE",
        help="Request parameters as key=value pairs.",
    )
    p.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Execute the ``call`` subcommand.

    :param args: Parsed CLI arguments.
    """
    from blesta_sdk.cli.formatters import parse_params, print_error, print_json

    params = parse_params(args.params)

    api = _build_cli_client(read_only=getattr(args, "read_only", False))

    if args.action is not None:
        response = api.submit(args.model, args.method, params, args.action)
    else:
        response = api.call(args.model, args.method, params)

    if response.status_code == 200:
        print_json(response.data)
    else:
        print_error(
            f"API error: HTTP {response.status_code}",
            exit_code=1,
        )
