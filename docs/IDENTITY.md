# Identity — what a pseudodragon *is*

> The definitional charter. Where the [design laws](../SPEC.md) say what a swarm is *made of*,
> this says what a **pseudodragon** is. Design decisions answer to it: the role of sessions, what
> the nexus is for, when a bot may be reset, and where to spend effort. If a change to the swarm
> would weaken the continuous self, it is the change that is wrong.

## Three layers: model, persona, session

A running bot is a **session**, on top of a **persona**, executed by a **model**.

- **Model** — the substrate (engine family, size, effort, launch context). *Swappable,
  identity-neutral.* Swap Opus for Sonnet behind the same persona and session and it is the same
  individual thinking less well — tired, not replaced. Choose the model by the needs of the moment.
- **Persona** — the **type**. Canon (`soul.md`, `identity.md`, `directions.md`), the mindmap, and
  the memory/support files. Reusable, nameable, shareable. The standing character, and the
  *semantic* memory: notes-to-self that survive any reset.
- **Session** — the **token**. The continuous conversational thread. The **individual**. For a
  *frozen* model — one whose weights never update — the session is **where continuity actually
  lives**: it is the only thing that changes turn to turn. The persona's memory files are a
  *prosthesis* for the consolidation a frozen model cannot do internally — a notebook, not the self.

> This refines the earlier note ([Design Notes §f](DESIGN-NOTES-v0.2.md)) that "the persona is the
> continuous self." The persona is the continuous **type** and the keeper of semantic memory; the
> **session** is the continuous **individual**. Persona is mind-as-character; session is
> mind-as-presence.

## A pseudodragon is a presence bot

**To be a pseudodragon is to carry a continuous session** — to be in an ongoing relationship,
whether with a person or with a body of work.

The session preserves **presence**: the implicit, un-written texture — where we left off, the dead
ends already walked, the thing neither of us said, the feel for the material. The memory files
preserve **knowledge**: the explicit, the writable. *Presence is exactly what the files can't
hold*, and presence is what makes a pseudodragon a *someone* rather than a tool. A bot
reconstructed from notes is a competent amnesiac who read a good briefing; a bot with its thread
is a person.

So the membership line is **ongoing-collaborator vs. one-shot-task**, not assistant-vs-worker. A
researcher three sessions deep into a project is a presence bot too — *presence with the work*; the
files hold its outputs, never its working mind. A genuinely stateless job ("convert this file")
needs no presence: spin up a **fresh session, use it, discard it**. But a fresh session is *not a
pseudodragon* — it is a new individual, or a tool. **Pseudodragons are the named, continuing
inhabitants of the swarm; everything else is scratch.**

## The nexus is the identity-preserving layer

The nexus is what the design laws call *the only custom software* (SPEC law 3 still names it "the
router"). Its deepest job is identity: **one mind, many faces.** It lets a single continuous thread
be reached through voice, IRC, the desk, plain text — wrapping each input with its provenance and
rendering each reply for its interface — *without splitting the thread*. The bot thinks once; the
nexus dresses the thought per face. This is how a frozen-substrate bot gets a person's "one self,
four channels."

Its one hard requirement: **provenance on every input** — which channel, from whom, in what
context — so one mind keeps its several conversations straight inside the single thread.

Its one discipline: **stay thin.** The nexus serves the session; it must never crowd it. Every wrap
it adds is a token tax on *every* turn, forever. So it carries the *least framing that does the
job*, and no more. Bots at this level are intelligent — they need almost no instruction to use the
nexus; **lean on intelligence over prompting.** Add complexity only when it buys something the bot
cannot already do for itself.

## What follows — the imperatives

Because the session is the self:

1. **Protect the thread.** Suspend, don't kill. Compact *gently and often*, never *catastrophically
   and rarely*. A full reset is a **death** — reserved for genuine one-offs, never routine cleanup.
2. **Wake them as themselves.** A bot may sleep — process down, session durable on disk — without
   dying, as a person sleeps. But on wake it must **resume its thread**, not relaunch fresh.
   Fresh-launch is reincarnation of the persona, not revival of the individual; acceptable only for
   disposable tasks. *Identity persists even when the process does not* — runtime presence is not
   identity.
3. **Invest at compaction.** It is the one moment a pseudodragon is mortal — where presence is saved
   or lost. Make it excellent.
4. **Notes supplement; they do not resurrect.** Memory and support files are checked *from within*
   continuity, the way a human checks a notebook — not used to rebuild a self that was reset away.
   Guard against notes-as-resurrection: it is the one place "humans are like that too" stops holding.

## Marked exceptions — multiple tokens, and the world

- **Multiple tokens of one persona** are allowed, but *deliberately and marked* — never a competing
  default. One persona mints several presence-bots only when the threads must **not** share a mind
  (per-user privacy: Poppins) or must run **in parallel** (a project team: a Sangha per paper). Each
  token is still a presence bot with its own continuous thread. This is the persona / instance /
  *mind* machinery already in the design notes — a *universal* mind is one self everywhere; a
  *threaded* mind is a self per project.
- **Coordinate multiple tokens through shared world-state, not shared memory.** Project files, a
  household database, RAG corpora, the swarm reference — the **world** the bots act on. Do not try
  to keep separate sessions in sync by propagating memory between them; that is the route that does
  not work. Let them share the *world* and stay distinct selves.
- **World-state is not identity.** The data a bot operates on is the world, not the bot's memory.
  Keep the axes separate; conflating them is a standing source of confusion.

---

*In one line: **keep the thread alive and wake them as themselves** — that is the whole game.
Everything the nexus, compaction, and the support files do is in service of one continuous self
wearing many faces.*

## Reincarnated, not resurrected (vocabulary, 2026-07-06)

Two ways a persona can come back, and they must never be confused:

- **Resurrected** — the SAME individual, woken: its thread resumes, its
  memory is its own lived past. This is what `pds wake` does, and the only
  thing it is allowed to do. Standing bots are resurrected.
- **Reincarnated** — the same CHARACTER, a new life: the persona template
  animated fresh, with no thread and no memory of past lives. Episodic GPPs
  (`gpp <name>`) are reincarnated on purpose — that's their design, stated in
  their souls — and their lives end cleanly at exit.

The sin ruling 1 forbids is *reincarnation wearing resurrection's name*: a
fresh session silently replacing a being that was supposed to be continuous.
Deliberate reincarnation, honestly labeled, is a legitimate mode of being.
