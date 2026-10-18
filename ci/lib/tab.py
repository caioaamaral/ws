#!/usr/bin/env python3
"""Checks bash completion the way a user gets it: an interactive bash on a pty, in a folder, loads bash-completion
(when installed) and runs a setup line, then for each case types the line and TAB (twice) and expects a word in what
the terminal shows, or (`!=`) expects it not to be shown.

Usage: tab.py <folder> <setup line> '<typed line>=<expected word>'... '<typed line>!=<absent word>'...
"""
import os
import pty
import re
import select
import sys
import time

root, setup, cases = sys.argv[1], sys.argv[2], sys.argv[3:]
pid, fd = pty.fork()
if pid == 0:
    os.chdir(root)
    os.execvp('bash', ['bash', '--noprofile', '-i'])


def read(seconds):
    out, end = b'', time.time() + seconds
    while time.time() < end:
        if select.select([fd], [], [], 0.1)[0]:
            try:
                out += os.read(fd, 65536)
            except OSError:
                break
    return re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\r', '', out.decode(errors='ignore'))


read(1.5)
os.write(fd, b'[ -f /usr/share/bash-completion/bash_completion ] && . /usr/share/bash-completion/bash_completion; '
             + setup.encode() + b' >/dev/null 2>&1; echo READY\n')
read(4)
failed = 0
for case in cases:
    absent = '!=' in case
    typed, expected = case.rsplit('!=' if absent else '=', 1)
    os.write(fd, b'\x15' + typed.encode() + b'\t\t')
    shown = read(2.5)
    # what was typed is echoed too: an absent word is looked for only after it
    after = shown.split(typed, 1)[-1] if typed in shown else shown
    if absent and re.search(r'(^|\s)' + re.escape(expected) + r'(\s|$)', after):
        print(f'   FAIL: "{typed}<TAB>" shows {expected!r}')
        failed = 1
    elif not absent and expected not in shown:
        print(f'   FAIL: "{typed}<TAB>" does not show {expected!r}')
        failed = 1
os.write(fd, b'\x15exit\n')
sys.exit(failed)
