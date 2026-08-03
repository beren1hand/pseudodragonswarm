# Documentation map

*Where to start, and what each document is for.*

This directory holds thirteen documents written for different readers at different
moments. This page exists so you don't have to guess which one you need.

---

## Start here

**New to the project?** Read in this order. You can stop after any step.

| # | Read | Why | Time |
|---|---|---|---|
| 1 | [`../README.md`](../README.md) | What a pseudodragon swarm *is* and the six ideas it rests on. Includes the Quickstart. | 15 min |
| 2 | [`OPEN-SOURCING.md`](OPEN-SOURCING.md) | **Read this before you install.** What ships vs. what stays on the operator's machine, and every site-specific knob you'll need to set. | 5 min |
| 3 | [`SECURITY-MODEL.md`](SECURITY-MODEL.md) | How one bot is kept from hijacking another: uid-per-bot, what's trusted vs. data, and the known residuals. **Read the residuals before you put anything sensitive in a bot's brain.** | 10 min |
| 4 | [`../SPEC.md`](../SPEC.md) | The implementation contract. The authority when this documentation and the code disagree. | long |

That's the working path. Everything below is reference, governance, or history.

---

## Reference — reach for these when you hit the thing they describe

| Document | Read it when |
|---|---|
| [`tool-registry.md`](tool-registry.md) | You're adding a tool and need the `#%` manifest format, or want to know what's already registered. |
| [`forge.md`](forge.md) | You're working on multi-bot IRC rounds — `{OVER}` turn-taking, budgets, the orchestrator. |
| [`MIGRATION.md`](MIGRATION.md) | You have an **existing** swarm to bring onto this version. Not needed for a fresh install. |
| [`IDENTITY.md`](IDENTITY.md) | You're writing a bot's canon — persona, soul, directions — and want the conventions. |
| [`DESIGN-NOTES-v0.2.md`](DESIGN-NOTES-v0.2.md) | You want the reasoning behind a v0.2 design decision. Explanatory, not normative. |
| [`storing-philosophers.md`](storing-philosophers.md) | You're using the corpus/RAG faculty and want the worked example. |

---

## Governance — optional, and genuinely separable

The swarm ships a constitution. **You do not need it to run the software.** It is
there because a society of long-running agents eventually needs one, and we would
rather hand you a considered draft than have you invent it under pressure.

| Document | What it is |
|---|---|
| [`constitution.md`](constitution.md) | Deliberately **anonymous**: it names offices, not officers; realm ranks, not realms. Any swarm may adopt it. Structured as plain speech first, then numbered clauses ("the letter"). |
| [`demo-charter.md`](demo-charter.md) | A **worked example** of filling the constitution in — an invented two-realm swarm with a five-seat council. **Fictional scaffolding**: copy the structure, replace every proper noun. |

If you adopt the constitution, write your own charter. The demo exists to show you
the shape, not to be adopted as-is.

---

## History — retained as a record, not as instructions

| Document | Status |
|---|---|
| [`CHARTER.md`](CHARTER.md) | The founding rulings of the swarm that wrote this framework. Provenance. |
| [`RELEASE-CHECKLIST-v0.2.md`](RELEASE-CHECKLIST-v0.2.md) | **HISTORICAL — does not bind current releases.** Its G-gates reference the retired shared-credential design. Retained because deleting a record is worse than marking it. |

---

## A note on what you'll find in here

Some of these documents describe designs that **were tried and withdrawn** — most
notably the shared-credential "keytab" auth model, which was retired in June 2026
after a single command wiped the fleet's logins. You'll find that story told plainly
in the main README and its receipts in the git history.

That is deliberate. A project whose pitch is auditability does not get to show only
the parts that worked. If you're evaluating whether to trust this software, the
withdrawn designs and the reasons for withdrawing them are better evidence than any
feature list — and you inherit our mistakes along with our code, so you are owed the
map to them.

**If a document here contradicts the code, the code is right and the document is a
bug.** Please report it.
