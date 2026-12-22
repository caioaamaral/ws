# Recorded outputs

What `ws` printed before the port, on the made-up instance of `tests/conftest.py` (HOME replaced by `<home>`), so
the port is held to the same output byte for byte. One change is made on purpose: the usage line of
`help-*.txt` gained `[-q|-v]`, the options the port added. `document-help.txt` has changed since, with the command: it now
describes `ws document roles` and the refusal of a kind turned off.

`claude/` holds what `ws claude` printed before its port, one file per case of `../claude_world.py` (the exit status,
stdout, stderr and the files the case shows), made by `../record_claude.py` from the script of 68b2cde; the transcripts
of that world are padded to one size and its running sessions name a pid no process has, so nothing depends on the
machine or the folder it runs in.

`make/` holds what `ws manifest`, `ws package` and `ws workspace` printed before their port, one file per case of
`../make_world.py` (made-up templates in the data folder, `LANG=C.UTF-8`: the bash's file order followed the
locale), made by `../record_make.py` from the scripts of f8f917b. One change is made on purpose: an option given no
value (`*-kind-no-value.txt`) is refused as the other wrong options are, `ws <command> new: --kind needs a value` and
exit 2, where bash printed its own `<script>: line <n>: 2: --kind needs a value` and exited 1.

`housekeeping/` holds what `ws housekeeping` printed before its port, one file per case of `../housekeeping_world.py`
(the exit status, stdout, stderr, the instance's links after the run and the files the case shows), made by
`../record_housekeeping.py` from a checkout of f8f917b.

`bootstrap/` holds what `ws bootstrap` printed before its port, one file per case of `../bootstrap_world.py` (fake
machines with a fake `uv` and `systemctl`, local bare repositories), made by `../record_bootstrap.py` from a checkout
of f8f917b. Changed since, as the fixes of `ws bootstrap <url>` changed its output: `url-clone-fails.txt` and
`url-instance-clash.txt` leave no staging folder, and the second refuses the instance before moving any of its
files, where bash moved those `mv -n` did not refuse. `url-empty-target.txt` is the port's own: bash moved the
clone into `<target>/clone` and refused it. The section on the ws inbox's
channel came later, with the plugin `ws-inbox`. `status/`, `activate/` and `deactivate/` hold what those commands printed, one file per case of
`../shell_world.py`, made by `../record_shell.py` from f8f917b with a fake `bash` that keeps the start file and the
environment `ws activate` hands it instead of opening a shell.

The help of `ws housekeeping`, `ws bootstrap` and `ws workspace` (`housekeeping/help.txt`, `bootstrap/help.txt`,
`make/workspace-*.txt`) is changed on purpose: it names the links module `ws.lib.links` and no longer the bash helper
`ws_settings`.
