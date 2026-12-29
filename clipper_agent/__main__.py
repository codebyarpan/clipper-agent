"""python -m clipper_agent page            open the page at http://localhost:8420
python -m clipper_agent import JOB --set NAME   bring in clips the older clipper finished"""
from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

from . import accounts, db, importer, web

DATA = Path(__file__).resolve().parent.parent / "data" / "clipper.db"


def main() -> None:
    p = argparse.ArgumentParser(prog="clipper_agent", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, default=DATA)
    sub = p.add_subparsers(dest="cmd", required=True)
    page = sub.add_parser("page")
    page.add_argument("--port", type=int, default=8420)
    bring = sub.add_parser("import")
    bring.add_argument("job", type=Path, help="a folder inside stream-clipper/jobs")
    bring.add_argument("--set", required=True, help="the account set these clips belong to; made if it is new")
    a = p.parse_args()
    if a.cmd == "page":
        server = web.make_server(a.db, a.port)
        threading.Thread(target=server.run_schedule, daemon=True).start()
        threading.Thread(target=server.run_finder, daemon=True).start()
        threading.Thread(target=server.run_editor, daemon=True).start()
        threading.Thread(target=server.run_checker, daemon=True).start()
        print(f"Clipper is at http://localhost:{a.port}  (Control+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return
    conn = db.connect(a.db)
    if not (a.job / "clips.json").is_file():
        sys.exit(f"No finished clips in {a.job}")
    found = {s["name"].lower(): s["id"] for s in accounts.list_sets(conn)}
    set_id = found.get(a.set.lower()) or accounts.add_set(conn, a.set, [], {})
    added, skipped = importer.import_job(conn, a.job, set_id)
    print(f"{added} clips added to {a.set}")
    for why in skipped:
        print(f"  skipped {why}")


if __name__ == "__main__":
    main()
