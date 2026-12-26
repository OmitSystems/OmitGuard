import os
import sys

from omit_guard import cli as guard_cli


AGENT_ENV = ("HERMES_AGENT", "AI_AGENT", "HERMES_SESSION_ID")


def setup(parser):
    sub = parser.add_subparsers(dest="omit_cmd")
    sub.add_parser("trace", help="show the original value for a placeholder").add_argument("token", nargs="?")
    sub.add_parser("status", help="show guard status")


def handle(args):
    cmd = getattr(args, "omit_cmd", None)
    if cmd == "trace" and any(os.environ.get(m) for m in AGENT_ENV):
        print("trace is for a human terminal", file=sys.stderr)
        return None
    if cmd == "trace":
        argv = ["trace", args.token] if args.token else ["trace", "--session"]
    elif cmd == "status":
        argv = ["status"]
    else:
        print("usage: hermes omit {trace,status}", file=sys.stderr)
        return None
    guard_cli.main(argv)
    return None
