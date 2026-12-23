"""The fast lane: ask likely boards every few minutes and act on new openings at once.

  python -m jobhunter.watcher

It reads only boards where jobs matched before or that hire in your country, on services that answer "nothing changed"
cheaply. Everything else, and the same application rules, stay with the 15-minute round in agent.py.
"""

import os
import sqlite3
import time
import traceback

from jobhunter import agent, boards, llm, net, planner, search
from jobhunter.paths import ROOT

PAUSE = 60  # seconds between looks at what is due
BATCH = 150  # boards in one look


def look(db, log):
    """One pass. Return the number of new matching openings."""
    conf = agent.settings()
    if conf["paused"] or not net.online():
        return 0
    notes = []
    new = boards.sweep(db, BATCH, notes.append, fast=True)
    db.execute("INSERT OR REPLACE INTO runs VALUES('watch', ?, ?)", (time.time(), "; ".join(notes)[:600]))
    db.commit()
    if not new:
        return 0
    log(f"{new} new openings")
    if llm.enabled():
        llm.rank(db, min(new, 30))
        if conf["planner"] or conf["planner_control"]:
            planner.shadow(db, log)
    agent.apply_round(db, agent.settings(), log)
    return new


def main():
    db = search.connect()
    agent.prepare(db)

    def log(message):
        print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)

    while True:
        try:
            look(db, log)
        except llm.Busy as e:
            log(str(e))
        except sqlite3.OperationalError as e:
            if "locked" not in str(e):
                traceback.print_exc()
            else:
                log("The database is busy. Trying again shortly.")
            db.rollback()
        except Exception:  # one bad pass must not end the service
            traceback.print_exc()
            db.rollback()
        time.sleep(PAUSE)


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
