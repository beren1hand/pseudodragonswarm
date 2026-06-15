# Design Notes v0.2 — a changelog of thinking

*Status: prep notes, not a release. Records how the v0.2 understanding revises
the v0 design (README.md + SPEC.md). This is a changelog of **thinking**, not of
code — nothing here instructs a push.*

---

## The one-sentence shift

**v0** framed Pseudodragon as *an application* — a `pseudodragonswarm` CLI plus four
bots, a custom router/classifier, a Telegram bridge, and a file-mail bus, all
running *on* a Linux box.

**v0.2** reframes it as *a way of using the box itself*: **a swarm is a Unix
machine**, not an app that runs on one. The operating system already provides
identity (uid), isolation (mode bits), capability (sudoers), audit (journald),
mail, storage, and runtime sockets. We stop re-implementing those and instead
**wire proven primitives together**. The only custom software left is a thin
**router** that teaches AI CLI agents to be citizens of that machine and to talk
on **IRC**.

Guiding heuristics for every revision below:

- **A swarm is a Unix machine.** If a thing can't be expressed as Unix state, it
  won't survive a reboot.
- **Old magic.** Reach for the oldest proven primitive; the older, the better.
  We mostly stay out of its way.
- **The router is the only custom code.**

---

## (a) Chat / transport

**WAS** — Two transports, both bespoke. Bots talked to each other by dropping
`*.msg` files into each other's `inbox/`, and a **custom router daemon
(`pds-router`)** read the undirected pile and *classified* each message with a
hand-rolled `pick_target()` — regex for an `@mention`, then a role-keyword
match, then a fallback to `conductor`/`assistant`. Humans reached bots over a
**Telegram bridge (`pds-telegram`)**, treated as a first-class, co-equal talk
channel right next to the shell. "Smart routing" was explicitly meant to live in
a `conductor` bot reasoning over the file pile.

**NOW** — **Chat is IRC.** A local `ngircd`; channels are rooms (`#forge`),
nicks are bots, and a human is just another nick in the room. There is no
custom classifier and no file-mail "bus" for live conversation. Turn-taking is
done by a **single serial orchestrator** that is the only thing allowed to
dispatch: it hands the floor to **one bot at a time and waits for the reply**
before moving on. A **budget** (`$N` = N laps of the room) is a hard stop. The
radio operators' proword **`{OVER}`** — telegraph's `K` prosign, ~180 years old
— is the turn terminator and rides as **visible channel text**: bare `{OVER}`
means round-robin to the next speaker, `{OVER: name}` directs the floor. The
router's transport framing `[Channel:Sender]` is invisible (stripped before the
wire); `{...}` is visible control.

**Telegram** is demoted from a co-equal lane to **an optional remote
front-door plugin** — a way to reach the swarm from your phone, bridged onto IRC
at the edge. It is **never the forge lane**; the bots' real conversation happens
on the local ircd, and Telegram (if installed at all) is a gateway nick, not the
bus.

**WHY** — IRC (RFC 1459, 1993; the protocol shape is older still) is the
oldest, most battle-hardened multi-party chat primitive in existence, with a
local daemon that needs no accounts, tokens, TLS, or cloud. It gives us rooms,
nicks, presence, and history for free — all things `pds-router` + `*.msg` were
re-inventing badly. Reliability comes from **serial dispatch**: one orchestrator,
one turn at a time, waiting — no concurrency between bots, no races, no runaway
loops, and a budget that mathematically terminates. The "smart classifier" was a
liability (a custom LLM-ish routing brain in the hot path); `{OVER}` replaces it
with a visible, deterministic, human-legible hand-off that any participant —
including the human — can read and use. *Proven in the VM this session: an
`ngircd` + `#forge` with the three cyclopes conversing reliably via the serial
orchestrator + budget + `{OVER}`.*

---

## (b) Filesystem layout

**WAS** — Everything lived under a single app-owned data root,
`/var/lib/pseudodragonswarm`, with the framework in `/opt/pseudodragonswarm`. The swarm's
internal structure was a **numbered "band" scheme** (`00 MindMap` … `99
Gardens`, with `brains/`, `comms/`, `reference/`, `state/`, `.secrets/` as the
v0 subset), described in SPEC as "extensible (full scheme adds utilities,
code…)". The bands were the *system's* organizing principle, and the wizard even
offered "flat / banded (numbered)" as a directory-style choice for the whole
install.

**NOW** — **The FHS owns the system layout.** The Filesystem Hierarchy Standard
*is* the framework's directory scheme. The mapping reads straight off the
mythology of Unix:

- identity / a bot's brain → its **home directory** (`soul.md` and
  `directions.md` are its `.profile`/dotfiles)
- the framework → **`/opt`**
- shared knowledge → **`/usr/share`** + **`/srv`**
- databases → **`/var/lib`**
- mail → **`~/Maildir`**
- runtime sockets → **`/run`**
- the audit trail → **journald**

The numbered band scheme is **retired at the system level.** Bands survive only
as an *optional, personal overlay inside an individual bot's home* — a way one
bot may choose to organize *its own* working notes, never the swarm's skeleton.

**WHY** — A swarm is a Unix machine, so its layout should be the layout every
Unix admin already knows and every tool already expects. Inventing a parallel
numbered hierarchy meant we owned (and had to document, defend, and migrate) a
filesystem convention the OS had already standardized decades ago. Deferring to
the FHS means survival, security, and discoverability are inherited, not built:
a reboot, a backup tool, a sysadmin's muscle memory all just work. Bands were a
useful *personal* habit; they were never a good *system* contract.

---

## (c) Bot isolation

**WAS** — v0 *did* give each bot its own Unix user (`pds-<name>`) — the strongest
idea in the original design — but the privilege story was thin and partly
shared. The secrets store was a single group-readable `pass`/gnupg directory all
`pds-*` bots could decrypt; the "freedom dial" tuned only the *sysadmin* bot's
sudo; and roles were named (`assistant`, `conductor`, …) without the roster
itself encoding a privilege model. In the household practice that fed v0, several
chat-only bots still ran under a human-ish or shared login.

**NOW** — **uid-per-bot is the hard default, and the roster *is* the privilege
map.** Every bot that writes code or does nontrivial filesystem work gets its
**own uid** (its home is its brain). Stateless episodic chatbots share **one
low-privilege "nobody-tier" user**. **No bot ever runs as the human's login** —
that boundary is absolute. The mythic **names map onto the capability model**, so
the roster reads as the security policy:

- **Hephaestus** — the forge: full sudo.
- **the cyclopes (Arges / Brontes / Steropes)** — his smiths: own uids, *scoped*
  sudo.
- **Tron** — the guard: zero credentials, read-only, its own group.
- **Topham** — the conductor: orchestration only, no destructive power.
- **Jane** — the assistant: her own service credentials and nothing else.

**Roles are the canonical key; the names are a swappable default.**

**WHY** — Isolation should be the kernel's job, expressed as Unix state, not a
sandbox abstraction we maintain. A shared secrets group or a human login is a
blast-radius waiting to happen; per-uid separation with the kernel as the bouncer
makes "what can this bot touch?" answerable by `id`, `ls -l`, and `sudoers`
instead of by reading our code. Encoding privilege into the *names* makes the
design self-documenting: you can audit the swarm by reading its cast list.
*Proven in the VM this session: the three cyclopes each ran as their own Unix
user.*

---

## (d) Auth

**WAS** — Two unsatisfying shapes. For the Claude engine, v0 leaned toward a
**per-bot login** (`pds auth <bot>` — "log a claude bot in, one-time
OAuth"), i.e. one OAuth dance per bot. Earlier household practice instead leaned
on a **shared config dir** so multiple bots could share one credential by reading
the same files. The first doesn't scale (N logins for N bots); the second leaks
(every bot can read the shared credential at rest).

**A detour we took and retired — the keytab (2026-06-15).** We *did* adopt the
Kerberos keytab model for a while: one master login → **sealed `0600` per-bot
copies** fanned into each bot's own `.claude` → a renew timer (`pds auth --all` /
`--redistribute`). It guarded at-rest reads correctly — but it sealed the *wrong
axis*. The copies all carried **one shared rotating refresh token**, so any single
bot's token-refresh rotated the secret out from under every other bot, and one
fan-out command re-blasted every bot's login at once. That failure mode fired for
real: **arges ran `pds auth --all` on 2026-06-15 and wiped the whole fleet's
logins** in a single stroke. Sealing made each copy unreadable by peers; it did
nothing about the shared secret being a single point of fleet-wide failure.

**NOW** — **Per-bot login, full stop.** Each bot's uid does its **own**
`claude /login`: its own OAuth dance, its own refresh token, in its own `0600`
`~/.claude/.credentials.json` owned by that uid. N bots = N logins — accepted as
the honest price of isolation, paid once per bot (the refresh token self-renews;
no fan-out, no shared master, no renew timer). `pds auth <bot>` is the **only**
write path; the keytab blast modes (`--all` / `--redistribute` / `--from*` /
`--import`) are disabled and `die` with a RETIRED message so the arges incident
can't recur. `pds authall` is now a **read-only fleet health check** — it asserts
each claude bot holds a *distinct* token fingerprint, a present refresh token, and
a non-expired credential, and walks you through `pds auth <bot>` for only the
unhealthy ones. Engines stay first-class and pluggable behind the one launcher
seam (Codex authenticates the same per-bot way via `CODEX_HOME`).

**WHY** — The keytab optimized for *one login* and paid for it with a shared
rotating secret; the right invariant turned out to be the opposite. Each principal
holding **its own** credential means each bot **self-heals** independently and no
single action — a bug, a fat-finger, or a confused bot following a stray
instruction — can take down more than one login. That is just the older, plainer
Unix answer (one account, one credential, the kernel keeps them apart) winning
over the cleverer shared-secret one. The convenience we gave up (a single human
login) was worth far less than the blast-radius we bought back. *Lesson banked:
when "intelligently shared" and "isolated" pull apart, isolation wins — the clever
sharing was a liability hiding as a convenience.*

---

## (e) What is the product?

**WAS** — "**A CLI + four bots + plugins.**" v0 described an installer that
stands up a `pseudodragonswarm` CLI, a seed of four default bots (sysadmin, tron,
assistant, conductor), a custom router, a Telegram bridge, and a plugin system —
i.e. *an application you install* that happens to use Unix users underneath.

**NOW** — **A set of conventions and a few tools that turn an ordinary Unix box
into a swarm.** The product is not an app; it's the *practice* of delegating
identity, isolation, capability, audit, mail, storage, and chat to the operating
system and the FHS, plus IRC for the room. **The router is the only custom code.**
Its single job is to be an **adapter registry**: each AI CLI (Claude Code first;
Codex, Gemini, aider next) gets a small adapter implementing a fixed **six-verb**
contract —

> `start`/`resume(session)`, `ready()`, `deliver(turn)`, `capture(reply)`,
> `turn_complete()`, `stop()`

— and the router wires it onto the Unix machine and IRC. The pitch becomes:
*"give me any AI CLI that does these six things and I make it a citizen of a Unix
swarm that talks on IRC."* Everything else — chat, identity, isolation, audit,
layout — the OS already wrote.

**WHY** — Framing it as an app obligated us to own a platform (its filesystem
scheme, its message bus, its auth, its isolation) and to keep them all working.
Framing it as conventions-over-Unix means the OS carries the weight and our
maintained surface shrinks to one well-defined adapter contract. Smaller custom
surface, more durable system, and a clean extensibility story: new engines are
new adapters, not new subsystems.

---

## (f) Personas, instances, and the *mind* — the scope of a continuous self

*Added 2026-06-15.*

**WAS** — One shape of bot: a uid whose home **is** its brain **is** its single
`--continue` session. Fine for a sysadmin (one mind, everywhere) — but it had no
first-class way to express *"a Sangha per paper."* Wanting one philosopher to work
on three of Steve's papers without bleeding context between them left two bad
options: cram all three into one undifferentiated session, or fork a whole new bot
(new uid, new home) per paper — and post-keytab, **a new uid = a new browser
login**, so "a fresh bot per paper" had just become genuinely expensive.

**NOW** — Split **persona** from **instance**, and make **mind** a declared
property of the roster.

- A **persona** is one Unix user / one login / one home = the **shared mind**
  (canon + git-backed mindmap + memory). The persona is the *continuous self*.
- An **instance** is that same persona **pointed at a project desk**:
  `cwd = projects/<proj>/.bots/<persona>/`, a per-project room (session), the
  project's sources ensembled onto the persona's base reading-list. Spawning an
  instance is `mkdir`+`chown` a desk and starting a project-room session — **no new
  user, no new login.**
- **`mind`** (roster column) names *the scope of the continuous self*, a trinary:
  **universal** = one mind system-wide (artificers, Jane); **threaded** = one mind
  per project (a Sangha per paper — shared memory across papers, isolated
  conversation per paper); **episodic** = a fresh self per conversation (the
  stateless forum autophilosophers — Socrates / Aristotle, who wake fresh per
  question; distinct from the *threaded* project-personas that keep a per-paper mind).
- Verbs: `pds spawn <persona> --project <proj>`, `pds attach <persona>@<proj>`,
  `pds instances`, `pds archive-project` (move-to-`history/`, not delete).
- **Group algebra:** a single-persona project needs no group (the persona owns its
  desk and the shared files); a multi-persona *team* (e.g. sangha + autosteve on one
  paper) gets one `proj-<proj>` setgid group on the shared `drafts/ notes/ sources/`
  (`g+rwX`), while each `.bots/<persona>/` desk stays `2750` persona-private.

**WHY** — Once a uid costs a login, isolation-by-uid is the wrong knob for
"same mind, different desk." The persona/instance split makes per-paper isolation
**free**: same user, same login, same memory; only the cwd (desk) and the room
(session) differ, and Claude Code already keys `--continue` per-cwd, so the
conversation isolation falls out for nothing. The `mind` trinary names the one
thing that actually varies between bot *kinds* — the **scope of the continuous
self** — instead of conflating "what kind of bot" with "how its sessions are cut."
And provenance (which project a thought came from) rides in the mindmap's
`projects/<proj>/` annex + the git commit, **not** in the uid — so attribution is a
property of the note, and the un-poisonable-corpus invariant (corpus stays
gateway-only, read-only) holds regardless of how coarse the uid grain is. *Proven
this session: sangha spawned @ ai_mindfulness — desk `2750`, in `proj-ai_mindfulness`,
shared mind git-backed and committed as the persona, corpus wired read-only.*

---

## (g) The Nexus over IRC — channels, modes, and role-correct power

*Added 2026-06-15. Builds on (a) chat/transport; supersedes the custom anvil
console (keeps its brain).*

**WAS** — (a) settled the **bot↔bot** lane: one room, a serial orchestrator,
round-robin, a `$N` budget, `{OVER}`. But **Steve↔bots WORK** — full-power
artificers building in parallel ("the firey anvil") — doesn't fit round-robin (it's
async, human-gated, no bot-to-bot chaining), and the first cut hand-rolled a custom
console whose two rough edges (async-print-while-typing, a clean abort) were
ballooning the UI.

**NOW** — **The Nexus is a bridge daemon over the same local `ngircd`: one IRC
channel per project, each with a roster and a MODE.** A claude session is
turn-based, not an event loop, so it can't "sit in IRC and watch" — the Nexus holds
the connection (a nick per bot), and when a bot is *free* it injects that bot's
unread channel messages, captures the reply at `{OVER}`, and posts it back under the
bot's nick. Modes are a **(permission, driver)** pair:

| mode | permission | driver |
|---|---|---|
| **safe / planning** | leashed (talk + board) | round-robin; bots MAY chain (`{OVER: name}`) |
| **firey** | full power (execute / sudo) | Steve gates every turn; **no** bot↔bot |
| **workshop** | write the project's files, no execute | Steve-driven; for corpus-facing writers |

**The coupling is the safety rule:** auto-chaining (bots triggering each other) is
allowed **only** when leashed; full power ⟹ Steve gates every turn. The forbidden
diagonal — **full power + auto-chain** — is exactly "this gets out of hand," and the
modes structurally exclude it. **Role-correct power** is the hard wall: the channel
command "go live" grants each bot the strongest power *safe for its role* — a
sysadmin → firey (sudo); a corpus-facing writer → workshop (write files, never
execute) — and a corpus-facing bot can **never** be handed sudo, whatever the
channel says. Read-state is **per-(bot, channel)** (persistent read-pointers in the
thread store). A **universal** bot runs ONE session the Nexus mode-switches per
delivery (relaunch; `--continue` carries the universal memory); a **threaded /
episodic** bot gets a session per project channel.

**WHY** — IRC is the OS-native multi-user chat — a room *is* a socket, the purest
form of "a swarm is a Unix machine." It dissolves the console's two rough edges for
free and throws in scrollback, notifications, logging, and **Steve's phone**;
channels *are* the per-project threads, natively. So we keep the brain we already
built (the firey scheduler, the anvil's leash/restore = the mode switch, the
per-room sessions = episodic channels, the persistent read-pointers, the roster) and
swap only the **face** (custom console → IRC). And the `(permission, driver)` modes
encode the swarm's one non-negotiable safety invariant — *full power and
bots-triggering-each-other must never coexist* — as a **structural property of the
room**, not a runtime check that could be forgotten. *Status: transport up (`ngircd`,
loopback, enabled at boot); the bridge daemon (generalize `pds-forge`) is the next
build, sliced as one channel × the artificers × firey end-to-end.*

---

## v0.2 north star

A swarm is a real Unix machine, not an app that runs on one: identity is a uid,
isolation is a mode bit, capability is sudoers, audit is journald, chat is a
local IRC room where bots take turns on `{OVER}`. We build almost nothing — we
wire the oldest proven primitives together and stay out of their way. The only
custom software is the router: an adapter registry that teaches any AI CLI six
verbs and makes it a citizen of that machine.
