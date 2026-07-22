#!/usr/bin/env python3
"""Hermetic tests for pds-conformance (the citizenship contract runner). The impure
edges (SMTP submit, postman route) are exercised via the module's own seams against
tempdir fixtures — no postfix, no live bots.

Run: python3 tests/test_conformance.py
"""
import os
import shutil
import sys
import tempfile
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
cf = SourceFileLoader("pds_conformance", os.path.join(LIBEXEC, "pds-conformance")).load_module()
pm = cf.pm

_fails, _tmp = [], []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


def mkdirs():
    d = tempfile.mkdtemp(); _tmp.append(d)
    return d


# probe_files: only conformance probes match
inbox = mkdirs()
open(os.path.join(inbox, "123-aa__from-arges.msg"), "w").write("x")
open(os.path.join(inbox, "124-bb__from-conformance.msg"), "w").write("probe")
check("probe_files: finds only the conformance probe",
      [os.path.basename(p) for p in cf.probe_files(inbox)] == ["124-bb__from-conformance.msg"])
check("probe_files: missing dir -> empty", cf.probe_files("/no/such") == [])

# clean_probes: removes probe from inbox + matching Maildir cur copy, leaves real mail
md = mkdirs()
os.makedirs(os.path.join(md, "cur"))
open(os.path.join(md, "cur", "1.M1:2,S"), "w").write(
    "Subject: %s\n\nprobe body\n" % cf.PROBE_SUBJ)
open(os.path.join(md, "cur", "2.M2:2,S"), "w").write("Subject: real mail\n\nkeep me\n")
cf.clean_probes("bot", inbox, md)
check("clean_probes: probe gone from inbox, real mail kept",
      cf.probe_files(inbox) == [] and os.path.exists(os.path.join(inbox, "123-aa__from-arges.msg")))
check("clean_probes: probe's Maildir archive copy removed, real archive kept",
      sorted(os.listdir(os.path.join(md, "cur"))) == ["2.M2:2,S"])

# check_mail end-to-end against fixtures: fake submit drops RFC822 into Maildir/new,
# the REAL postman relay carries it to inbox/ — asserting the actual contract seam.
import pwd as _pwd
ME = _pwd.getpwuid(os.getuid()).pw_name
root = mkdirs()
reg = os.path.join(root, "bots.tsv")
open(reg, "w").write(f"cbot\trole\t{ME}\tcore\tbrains/cbot\tuniversal\tlair\n")
md2 = mkdirs()
brain = mkdirs()
os.makedirs(os.path.join(brain, "inbox"))

real_maildir, real_brain, real_submit = pm.maildir_for, pm.brain_of, cf.submit_probe
pm.maildir_for = lambda b, r=None: md2
pm.brain_of = lambda b, r=None, s=None: brain


def fake_submit(bot, user):
    new = os.path.join(md2, "new")
    os.makedirs(new, exist_ok=True)
    with open(os.path.join(new, "1784.M1.probe"), "w") as f:
        f.write("From: conformance@pseudodragonlair\nSubject: %s\n"
                "X-PDS-From-Bot: conformance\nX-PDS-To-Bot: cbot\n"
                "X-PDS-Channel: bmail\n\nprobe\n" % cf.PROBE_SUBJ)
    return True, ""


cf.submit_probe = fake_submit
ok, detail = cf.check_mail("cbot", reg, wait_s=3)
check("check_mail: probe travels Maildir -> postman relay -> inbox = CONFORMS",
      ok and "received" in detail)
check("check_mail: probes cleaned after verdict",
      cf.probe_files(os.path.join(brain, "inbox")) == []
      and all(cf.PROBE_SUBJ not in open(os.path.join(md2, "cur", f)).read()
              for f in os.listdir(os.path.join(md2, "cur"))))

# the stranded-mail class: recipient has NO inbox -> must FAIL (this is yesterday's bug)
shutil.rmtree(os.path.join(brain, "inbox"))
ok, detail = cf.check_mail("cbot", reg, wait_s=2)
check("check_mail: no inbox to receive in -> VIOLATION named",
      not ok and "NEVER arrived" in detail)

# submit failure surfaces as its own verdict
cf.submit_probe = lambda b, u: (False, "postmaster down")
ok, detail = cf.check_mail("cbot", reg, wait_s=1)
check("check_mail: submit failure -> FAIL with reason", not ok and "postmaster down" in detail)

cf.submit_probe = real_submit
pm.maildir_for, pm.brain_of = real_maildir, real_brain

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for t in _tmp:
    shutil.rmtree(t, ignore_errors=True)
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
