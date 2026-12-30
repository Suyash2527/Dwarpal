"""python -m dwarpal [serve|gateway|verify|evaluate]"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(prog="dwarpal", description="A security gateway between an AI agent and its tools.")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="run the dashboard, the demo company and the HTTP gateway")
    s.add_argument("--open", action="store_true", help="open the dashboard in the browser")
    g = sub.add_parser("gateway", help="protect one MCP server over stdio")
    g.add_argument("--server", help="command that starts the MCP server to protect (default: the demo company)")
    g.add_argument("--task", default="", help="the person's request, so its values count as theirs")
    v = sub.add_parser("verify", help="check an exported register, with nothing but the public key inside it")
    v.add_argument("file", type=Path)
    e = sub.add_parser("evaluate", help="run the attack and task suite")
    e.add_argument("--out", type=Path, default=Path("results"))
    a = ap.parse_args()

    if a.cmd == "gateway":
        from .app import DATA
        from .gateway import main_stdio

        main_stdio(DATA, a.server, a.task)
    elif a.cmd == "verify":
        from .verify import verify_file

        sys.exit(verify_file(a.file))
    elif a.cmd == "evaluate":
        from .evals.run import main as evaluate

        evaluate(a.out)
    else:
        import uvicorn

        from .app import PORT, PUBLIC_URL

        print(f"\n  Dwarpal is at {PUBLIC_URL}\n  Press Ctrl+C to stop.\n")
        if getattr(a, "open", False):
            threading.Timer(1.5, webbrowser.open, [PUBLIC_URL]).start()
        uvicorn.run("dwarpal.app:app", host=os.environ.get("HOST", "127.0.0.1"), port=PORT, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
