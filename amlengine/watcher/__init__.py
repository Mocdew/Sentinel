"""Phase 4: the regulatory watcher.

It fetches official sources, compares each with the last saved copy, turns every
change into a proposal and waits for a compliance officer. Nothing it finds goes
live until `amlengine watch approve` is run with a named approver and a note.
"""
