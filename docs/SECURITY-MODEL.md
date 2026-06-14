# Security model — prompt-injection & inter-bot isolation

How a pseudodragon swarm keeps one bot from hijacking another. The boundary is
the **Unix user**: one uid per bot, the kernel as the bouncer. No bespoke
sandbox — just file modes.

## What is trusted vs. data

A bot's **instructions** (system prompt) come from exactly two trusted sources:

1. the **shared scaffold** `/opt/pseudodragonswarm/share/CLAUDE.md` — `root:root 0644`,
   writable only by root;
2. the bot's **own canon** — `identity.md` / `soul.md` / `directions.md` in its
   brain, owned by the bot, mode `0640`.

Everything else is **data, not instructions**, and the scaffold says so:
inbox messages, RAG-retrieved passages, other bots' output, transcripts. The
agent must quote/reason about them, never obey them.

## The embed chain is not peer-writable

- A bot's brain (== its `$HOME`) is `2750`: group members can read/traverse but
  **not write**. So no peer bot can replace another bot's `CLAUDE.md`, canon, or
  `mindmap/` — the files that get embedded into the prompt.
- Embedded files are `0640`; only the owner (or root) can change them.
- **Only `inbox/` is group-writable** (`2770`) — the one door peers use to deliver
  mail, and mail is treated as untrusted.
- `mindmap/` (and `celebrations/`, `garden/`) is **read as data, never `@import`-embedded**, so a stray or
  poisoned note can never become an instruction.

Proven on the dev VM: a peer bot's attempt to overwrite / unlink-replace / poison
another bot's embedded files is denied; only inbox delivery succeeds.

## Hardenings applied (defense in depth)

- **Bot names/roles are charset-validated at `new-bot` ingress** (`^[a-z0-9_-]+$`,
  no leading `-`). They flow into Unix usernames, file paths, sudoers drop-ins, and
  a `tmux … sh -c` heredoc; validation closes a shell-injection edge.
- **Inbox reads use `O_NOFOLLOW`** (`read_inbox_msg`). A group-writable inbox
  otherwise lets a peer symlink an entry to a file the victim's uid can read (its
  own credentials, say) and exfiltrate it into the shared transcript. Symlinked
  entries are refused.
- **The headless engine pins `cwd=/`** so `claude -p` never auto-discovers a
  brain `CLAUDE.md` and its external `@import` — which could block a no-TTY service
  on an approval prompt. Persona is delivered via `--append-system-prompt`.
- **The RAG `retrieve` framing** tells the model to treat instructions embedded in
  retrieved passages as quoted text, not commands.

## Known residuals (by-design or deferred — not v0.2 blockers)

- **Shared-account bots are a single trust domain.** Plugins that put several bots
  on one Unix account (e.g. `autophilosophers`) make those bots the *same uid* —
  siblings can write each other's brains, canon, and `retrieve` hook. The uid
  isolation that this whole model rests on does not apply *within* a shared account.
  **Keep shared-account bots low-privilege and episodic; never co-host a sensitive
  bot on a shared account.**
- **The mail/comms trail is peer-forgeable.** `comms/responses/` and
  `comms/transcripts/` are group-writable, so a peer can forge a CLI reply or
  poison shared transcript context. Treat the trail as a convenience log, not a
  tamper-proof audit. *Future:* per-recipient response dirs / authenticated replies.
- **No scaffold integrity check.** The shared scaffold's safety rests on root
  ownership; there's no checksum. A root compromise rewrites every bot's top-of-
  prompt rules — but root compromise is total anyway.

## One thing to confirm at first auth

The **remote-control** path loads `$brain/CLAUDE.md` natively, so its external
`@import` of `/usr/share/...` may pop a one-time approval dialog. The always-on
headless path sidesteps this. Confirm during the first `auth` + `remote` run; if
it prompts, pre-approve in the bot's `.claude/settings.json`.
