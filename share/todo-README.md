# The shared todo board

A team-wide task board for the artificers and Steve — distinct from each bot's
own `todo.md` (which stays private). It lives at `comms/todo/` and follows the
same idea as bmail: **a task is a file; its state is which directory it's in;
moving it (`mv`) is the transition; the trail is the log.**

## Layout — state is the directory

```
comms/todo/
  open/    things to do (and unclaimed/just-created tasks)
  doing/   in progress (someone has picked it up)
  done/    completed — the archive, kept for reference
```

To advance a task, move its file: `open/ → doing/ → done/`.

## A task is one short-named file

The **filename is a very short description** — that's all. Everything else lives
*inside* the file as front-matter + notes:

`comms/todo/open/wire-poppins-telegram.md`
```markdown
---
owner: brontes          # who's responsible (a name, not the Unix file owner)
created: 2026-06-14
---
Wire pds-telegram for Poppins.

Acceptance / notes go here. Link related tasks or memories freely.
```

Conventions:
- **`owner:` is a field, not the filesystem owner.** Files are group-writable
  (default ACL gives the `pseudodragonswarm` group `rw`), so anyone can pick up,
  reassign, or edit a peer's task. Re-assign by editing `owner:` and/or moving it.
- Keep filenames kebab-case and short; put the detail inside.
- Done tasks: leave them in `done/` as the archive. Add a `completed:` line if
  you like, but the file's location is the source of truth.

## Who edits it, and how

- **Steve + the artificers**, any time, with normal tools (VS Code's tree view is
  the interface — no special CLI needed).
- **At the anvil**, seated artificers are leashed to *only* read/talk and edit
  this board. Creating and assigning tasks together is the point of that room —
  agree on work, then write it as a task file in `open/` with an `owner:`.

This file is a copy of the convention; the live board is `comms/todo/`.
