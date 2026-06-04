# Pseudodragon — test entrypoints. stdlib + base-system only (no pip, no bats).
.PHONY: test test-py test-sh test-live

test:        ## run the whole suite (live integration auto-skips)
	@tests/run all

test-py:     ## only the python unittest suite (pure-logic tests)
	@tests/run py

test-sh:     ## only the bash checks (mail round-trip, keytab invariants)
	@tests/run sh

test-live:   ## include the live end-to-end smoke (needs a running swarm)
	@PDS_TEST_LIVE=1 tests/run all
