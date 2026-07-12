#!/usr/bin/env python3
"""Timeline test for Poppins's configurable escalation engine (pds-poppins-nudge::run_escalations
+ the escalations table/tools in pds-chores-mcp). Drives a simulated day against a temp DB and
asserts the right prompts fire at the right minutes — the curve, bedtime, morning camera-gate,
delay/resume, and parent escalation. No network, no MCP client, no real clock.

Run: python3 tests/test_escalation_engine.py
"""
import datetime
import os
import sqlite3
import sys
import tempfile
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
LIBEXEC = os.path.join(os.path.dirname(HERE), "libexec")  # plugins/household/libexec


def _load(name, fname):
    return SourceFileLoader(name, os.path.join(LIBEXEC, fname)).load_module()


def main():
    tmp = tempfile.mkdtemp()
    db = os.path.join(tmp, "chores.db")
    os.environ["PDS_CHORES_DB"] = db

    chores = _load("pds_chores_mcp", "pds-chores-mcp")
    chores.DB_PATH = db
    chores.RESPONSES_DIR = os.path.join(tmp, "responses")
    nudge = _load("pds_poppins_nudge", "pds-poppins-nudge")
    nudge.DB = db

    # people: one child + two parents
    chores.t_add_person("Steve", "111", "16:00", "parent")
    chores.t_add_person("Ellie", "222", "16:00", "parent")
    chores.t_add_person("Polly", "333", "19:00", "child")
    # the policy under test
    chores.t_set_escalation("Polly", "dishes and pots", start_time="7pm", curve="5,4,3,2,1",
                            window_min="60", bedtime="10pm", wake_time="9am",
                            camera_verify="yes", parents="Steve, Ellie")

    con = sqlite3.connect(db); con.row_factory = sqlite3.Row
    parents = con.execute("SELECT name, chat_id FROM people WHERE role='parent'").fetchall()

    # controllable "when did Polly last message" — the reply signal
    last_seen = {"epoch": 0}
    nudge.last_seen_epoch = lambda person: last_seen["epoch"]
    # controllable "when did a parent last speak on the child's behalf" — the relay signal
    parent_spoke = {"epoch": 0}
    nudge.parent_spoke_epoch = lambda person, parents: parent_spoke["epoch"]

    D = datetime.date(2026, 7, 10)

    def tick(hh, mm, day=D):
        """Run one scheduler minute; return [(person, subject)] of prompts sent."""
        now = datetime.datetime.combine(day, datetime.time(hh, mm))
        sent = []
        nudge.run_escalations(con, now, lambda p, c, b, s: sent.append((p, s)), parents, dry=False)
        return sent

    def phase():
        return con.execute("SELECT phase FROM escalations WHERE person='Polly'").fetchone()["phase"]

    def reset():
        """Return the policy to a clean pre-day state (idle, nothing done today)."""
        con.execute("UPDATE escalations SET phase='idle', last_done_day=NULL, cycle_start=NULL, "
                    "next_fire=NULL, step=0, delay_until=NULL, parent_start=NULL WHERE person='Polly'")
        con.commit(); last_seen["epoch"] = 0; parent_spoke["epoch"] = 0

    fails = []

    def check(label, cond):
        print(("  ok  " if cond else " FAIL ") + label)
        if not cond:
            fails.append(label)

    # --- 1. the back-off curve: FIRST at 7:00, then +5,+4,+3,+2,+1,+1 ---------------------
    reset()
    check("7:00 -> first reminder to Polly", tick(19, 0) == [("Polly", "escalation")])
    check("7:00 -> phase annoying", phase() == "annoying")
    check("7:03 -> nothing (mid-gap)", tick(19, 3) == [])
    check("7:05 -> prod (curve[0]=5)", tick(19, 5) == [("Polly", "escalation")])
    check("7:09 -> prod (curve[1]=4)", tick(19, 9) == [("Polly", "escalation")])
    check("7:12 -> prod (curve[2]=3)", tick(19, 12) == [("Polly", "escalation")])
    check("7:14 -> prod (curve[3]=2)", tick(19, 14) == [("Polly", "escalation")])
    check("7:15 -> prod (curve[4]=1)", tick(19, 15) == [("Polly", "escalation")])
    check("7:16 -> prod (tail repeats 1)", tick(19, 16) == [("Polly", "escalation")])

    # --- 2. 'done' closes it for the day -------------------------------------------------
    chores.t_escalation_done("Polly")
    check("after done -> phase idle", phase() == "idle")
    check("7:17 after done -> silent", tick(19, 17) == [])
    check("re-arm blocked same day (done)", tick(19, 30) == [])

    # --- 3. delay -> resume --------------------------------------------------------------
    reset()
    tick(19, 0)                                   # arm
    con.execute("UPDATE escalations SET phase='delayed', delay_until=? WHERE person='Polly'",
                (int(datetime.datetime.combine(D, datetime.time(20, 0)).timestamp()),))
    con.commit()
    check("delayed before delay_until -> silent", tick(19, 50) == [])
    check("at delay_until (8:00) -> resume", tick(20, 0) == [("Polly", "escalation")])
    check("resume -> phase annoying", phase() == "annoying")

    # --- 4. bedtime cutoff ---------------------------------------------------------------
    reset()
    tick(19, 0)
    last_seen["epoch"] = int(datetime.datetime.combine(D, datetime.time(19, 30)).timestamp())  # she replied (engaged)
    check("10:00pm -> one bedtime note", tick(22, 0) == [("Polly", "escalation")])
    check("bedtime -> phase bedtime", phase() == "bedtime")
    check("10:30pm -> silent (no messages after bedtime)", tick(22, 30) == [])

    # --- 5. morning camera-gate (next day 9:00am) ----------------------------------------
    nxt = D + datetime.timedelta(days=1)
    check("9:00am -> camera-check prompt", tick(9, 0, day=nxt) == [("Polly", "escalation")])
    check("morning -> phase morning (awaiting your camera verdict)", phase() == "morning")
    #   camera showed it still dirty -> you call escalation_resume
    chores.t_escalation_resume("Polly")
    check("resume after dirty camera -> annoying", phase() == "annoying")

    # --- 6. parent escalation: a full hour, NO reply -> tell Steve AND Ellie --------------
    reset()
    tick(19, 0)                                   # arm; last_seen stays 0 (no reply all hour)
    out = tick(20, 0)                             # 60 min later
    check("8:00pm no-reply -> escalate to both parents",
          sorted(p for p, _ in out) == ["Ellie", "Steve"])
    check("parent escalation -> phase parent", phase() == "parent")

    # --- 7. same window BUT she replied -> no parent escalation (engaged) -----------------
    reset()
    tick(19, 0)
    last_seen["epoch"] = int(datetime.datetime.combine(D, datetime.time(19, 40)).timestamp())
    check("8:00pm WITH a reply -> parents NOT told", tick(20, 0) == [])
    check("replied-at-window -> phase waiting", phase() == "waiting")

    # --- 8. defer-to-START-late from IDLE (missed window) — Steve's use case -------------
    reset()                                       # idle, nothing done, window (7pm) "missed"
    dl = int(datetime.datetime.combine(D, datetime.time(21, 30)).timestamp())
    con.execute("UPDATE escalations SET phase='delayed', delay_until=? WHERE person='Polly'", (dl,))
    con.commit()
    check("9:00pm (before deferred time) -> silent", tick(21, 0) == [])
    check("9:30pm (deferred start) -> reminders begin", tick(21, 30) == [("Polly", "escalation")])
    check("late-started -> phase annoying", phase() == "annoying")

    # --- 9. parent phase: hourly child reminder ALWAYS; parents re-nagged after the threshold ----
    nudge.ESCALATE_PARENTS_AFTER_HRS = 2
    reset(); tick(19, 0); tick(20, 0)                 # arm -> escalate -> phase parent (parent_start=8pm)
    check("parent phase, 1h in (< 2h threshold) -> only the child re-nagged",
          tick(21, 0) == [("Polly", "escalation")])
    check("still phase parent", phase() == "parent")

    nudge.ESCALATE_PARENTS_AFTER_HRS = 1              # threshold now reached at parent_start + 1h
    reset(); tick(19, 0); tick(20, 0)
    check("parent phase past threshold -> child hourly reminder AND both parents nagged",
          sorted(tick(21, 0)) == [("Ellie", "escalate"), ("Polly", "escalation"), ("Steve", "escalate")])
    nudge.ESCALATE_PARENTS_AFTER_HRS = 2              # restore default

    # --- 10. a PARENT replies on the child's behalf -> the engine backs off ----------------
    #   Ellie: "I don't think Nick is at work today" should stop the machine pestering the
    #   child AND stop it robotically escalating back to the parent who just spoke.
    reset()
    tick(19, 0)                                      # arm; child stays silent
    parent_spoke["epoch"] = int(datetime.datetime.combine(D, datetime.time(19, 20)).timestamp())
    check("parent spoke mid-curve -> no prod sent", tick(19, 25) == [])
    check("parent spoke -> phase waiting (not escalated back to parents)", phase() == "waiting")

    reset()
    tick(19, 0); tick(20, 0)                         # arm -> window with no reply -> phase parent
    check("no reply at window -> phase parent", phase() == "parent")
    parent_spoke["epoch"] = int(datetime.datetime.combine(D, datetime.time(20, 30)).timestamp())
    check("parent answers during parent phase -> hourly re-nag stops", tick(21, 0) == [])
    check("parent answered in parent phase -> phase waiting", phase() == "waiting")

    print()
    if fails:
        print("FAILED (%d): %s" % (len(fails), "; ".join(fails)))
        sys.exit(1)
    print("OK — escalation engine: curve, done, delay/resume, bedtime, morning camera-gate, "
          "parent escalation (no-reply vs engaged) all fire correctly.")


if __name__ == "__main__":
    main()
