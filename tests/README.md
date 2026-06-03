# Pseudodragon — core unit tests

stdlib + base-system only (python3 `unittest`, plain bash). No pip, no `bats`.
The tests are grounded in the REAL code: the python tests `import` a verbatim copy
of the IRC orchestrator (`fixtures/pd_forge_copy.py`); the bash tests `source` the
real `lib/pdlib.sh` and the real keytab block (`fixtures/auth_all_block.sh`).

## Run

```
make test                  # everything (live integration auto-skips)
make test-py               # python unittest suite only
make test-sh               # bash checks only
make test-live             # also the live end-to-end smoke (needs a running swarm)

tests/run                  # same as `make test`
sudo PD_TEST_ROOT=1 tests/run sh    # full keytab ownership / peer-cannot-read invariants
PD_TEST_LIVE=1 tests/run            # include the live smoke
```

## What each file covers

| file | grounds against | covers |
|------|-----------------|--------|
| `test_over_and_budget.py` | `pd-forge.py` `parse_over`, `OVER_RE`, `BUDGET_RE`, `CYCLOPES`, `run_convo` | `{OVER}` terminator (bare / directed / nonmember-fallback / end-anchored), `$N` budget math, round-robin + directed-handoff turn selection, hard budget cap (no runaway) |
| `test_irc_parsing.py` | `pd-forge.py` `Conn.feed`, `Forge.loop`, `TRIGGER_RE` | PING→PONG, 001→JOIN gate, PRIVMSG sender/body extraction, own-nick skip, `forge: …$N` trigger (+ a CHARACTERIZATION test pinning the `forge:`-with-no-topic edge) |
| `test_notation.py` | `pd-forge.py` `OVER_RE`; `pd-council` `{braces}` rule | `[Channel:Sender]` transport stripped before the wire; `{OVER}`/`{system}` stay visible; council `{braces}` direct-line |
| `test_adapter_contract.py` | `lib/engine/{claude,ollama}`, `pdlib.sh::engine_generate`, `pd-bot-run::engine_reply` | the 6-verb adapter interface (documented + a conforming reference adapter) and the real engine seam I/O shape + capture-never-empty degradation |
| `test_codex_engine.sh` | `lib/engine/codex` (against a stub `codex`) | the Codex adapter: `{system,prompt}` JSON → reply via `codex exec --output-last-message`, persona folded into the prompt, `--model` passthrough, capture-never-empty on both codex-absent and codex-failed (auth) paths |
| `test_mail_roundtrip.sh` | `lib/pdlib.sh` `pd_msg_write`, `pd_register_bot`, `pd_bots`, `pd_bot_role`, `pd_brain`, `pd_user` | bot→bot mail round-trip, `.msg` format (SPEC.md), atomic tmp+mv delivery, router/swarm routing, registry no-dup |
| `test_keytab.sh` | `auth_all_block.sh` `_resolve_ccd`, `_bot_engine`, `_distribute_keytab`; `cmd_auth_status` find-expr | ccd resolution (dedicated vs shared account), engine.conf override, auth detection, sealed mode-600 + per-uid ownership, claude-only distribution, master-missing guard, **root tier**: live cross-uid peer-cannot-read |
| `test_integration_live.sh` | the installed CLI | SKIP-BY-DEFAULT: `say` deliver+capture, router classification, `doctor` green |

## Fixtures / live services

- `fixtures/pd_forge_copy.py` and `fixtures/auth_all_block.sh` are verbatim copies of
  the prep artifacts (`/tmp/pd-forge.py`, `/tmp/auth_all_block.sh`). Refresh them when
  the originals change. `pd-forge` is import-safe (its top level is only defs +
  constants + an `__main__` guard), so importing it never opens a socket or spawns a bot.
- The bash tests build a hermetic `$SWARM_ROOT` under `mktemp -d` and need no root for
  the default tier. The keytab root tier creates two ephemeral system users (and deletes
  them on exit) to prove the cross-uid seal; without root those assertions skip.
- `test_integration_live.sh` is the only test that touches live systemd services; it
  skips unless `PD_TEST_LIVE=1` and `pseudodragon` is on `PATH`.
