# Recorded outputs

What `ws` printed before the port, on the made-up instance of `tests/conftest.py` (HOME replaced by `<home>`), so
the port is held to the same output byte for byte. One change is made on purpose: the usage line of
`help-*.txt` gained `[-q|-v]`, the options the port added. `document-help.txt` has changed since, with the command: it now
describes `ws document roles` and the refusal of a kind turned off.

`claude/` holds what `ws claude` printed before its port, one file per case of `../claude_world.py` (the exit status,
stdout, stderr and the files the case shows), made by `../record_claude.py` from the script of 68b2cde; the transcripts
of that world are padded to one size and its running sessions name a pid no process has, so nothing depends on the
machine or the folder it runs in.
