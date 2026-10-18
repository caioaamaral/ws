#!/usr/bin/env python3
"""Tests the cost guards of session-eval.py without a real session: a fake `claude -p` (this script with --fake)
prints the event stream a session prints with --include-partial-messages, and watch_session() must kill a runaway
the moment it passes its limit, leave a short session alone, report a timeout, apply the USD cap, count each message
once (and no subagent's), and keep the partial events out of the stream file. It also checks the run guard
(Runner.over_budget) and the estimate (expectations) on a small ledger of its own. Prints one line per check and exits
1 if one fails; writes only in a temporary folder.

Usage: test-guards.py           run the checks
       test-guards.py --fake N  play a session of N messages of 3,000 output tokens (what the checks run)
"""

import importlib.util
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent


def fake(n):
    """N assistant messages as Claude Code streams them: message_start with the first output tokens, the assistant
    event (the same few), message_delta with all of them; a subagent's message in between, which must not count."""
    say = lambda event: print(json.dumps(event, separators=(',', ':')), flush=True)
    say({'type': 'system', 'subtype': 'init'})
    for i in range(n):
        usage = {'input_tokens': 10, 'cache_read_input_tokens': 20000}
        say({'type': 'stream_event', 'parent_tool_use_id': None,
             'event': {'type': 'message_start', 'message': {'id': f'm{i}', 'usage': usage | {'output_tokens': 2}}}})
        say({'type': 'stream_event', 'parent_tool_use_id': 'toolu_sub',
             'event': {'type': 'message_delta', 'usage': {'output_tokens': 50000, 'input_tokens': 900000}}})
        for _ in range(2):   # the assistant event comes once per content block, with the usage of message_start
            say({'type': 'assistant', 'message': {'id': f'm{i}', 'usage': usage | {'output_tokens': 2}, 'content': []}})
        say({'type': 'stream_event', 'parent_tool_use_id': None,
             'event': {'type': 'message_delta', 'usage': usage | {'output_tokens': 3000}}})
        time.sleep(0.2)
    say({'type': 'result', 'result': 'done', 'total_cost_usd': 0.1, 'num_turns': n, 'usage': {'output_tokens': 3000 * n}})


def load():
    spec = importlib.util.spec_from_file_location('session_eval', HERE / 'session-eval.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    if sys.argv[1:2] == ['--fake']:
        return fake(int(sys.argv[2]))
    if sys.argv[1:]:
        print(__doc__.strip())
        return 0
    se = load()
    tmp = Path(tempfile.mkdtemp(prefix='test-guards.'))
    failed = []

    def check(name, ok, detail=''):
        print(f"   {'ok  ' if ok else 'FAIL'} {name}" + (f': {detail}' if detail and not ok else ''))
        if not ok:
            failed.append(name)

    def session(name, n, timeout, **limits):
        started = time.time()
        reason, totals = se.watch_session([sys.executable, str(Path(__file__).resolve()), '--fake', str(n)], tmp,
                                          os.environ.copy(), tmp / f'{name}.jsonl', tmp / f'{name}.err', timeout,
                                          {'out': None, 'in': None, 'usd': None, 'price': (6e-5, 2.5e-7)} | limits)
        return reason, totals, time.time() - started

    reason, totals, took = session('runaway', 20, 60, out=10000)
    check('a runaway is killed past its output limit', reason == 'killed: 12,000 output tokens, over the limit of 10,000',
          reason)
    check('it is killed at once, not at its end', took < 3, f'{took:.1f} s')
    lines = [json.loads(line) for line in open(tmp / 'runaway.jsonl')]
    check('the stream file keeps the events but not the partial ones',
          lines and not any(e['type'] == 'stream_event' for e in lines), f'{len(lines)} lines')
    reason, totals, _ = session('short', 2, 60, out=10000, **{'in': 200000})
    check('a short session ends untouched', reason is None and totals['out'] == 6000 and totals['in'] == 40020,
          f'{reason} {totals}')
    reason, _, took = session('slow', 50, 1)
    check('a timeout is reported as such', reason == 'timeout' and took < 3, f'{reason} after {took:.1f} s')
    reason, _, _ = session('dear', 20, 60, usd=0.5)
    check('the USD cap kills', (reason or '').startswith('killed:') and 'USD' in reason, reason)

    args = types.SimpleNamespace(max_cost=None, max_usage=40, max_window=70, max_weekly=None, max_overrun=1.5,
                                 overrun_after=4)
    runner = se.Runner.__new__(se.Runner)
    runner.args, runner.lock, runner.stopped = args, se.threading.Lock(), None
    runner.last_usage = runner.start_usage = runner.last_week = runner.start_week = None
    runner.cost = runner.expected_done = 0.0
    runner.done, stopped_at = 0, None
    for n in range(1, 10):   # sessions expected at 0.20 USD that cost 0.40
        runner.cost, runner.expected_done, runner.done = runner.cost + 0.4, runner.expected_done + 0.2, n
        if runner.over_budget():
            stopped_at = n
            break
    check('the run guard stops after --overrun-after sessions at twice their expectation', stopped_at == 4,
          f'stopped at {stopped_at}')
    runner.stopped, args.max_overrun = None, 0
    check('--max-overrun 0 turns it off', not runner.over_budget())

    results = tmp / 'experiments' / 'report' / 'results' / 'r1'
    results.mkdir(parents=True)
    past = [('plain', 'a', 0.2, 1000), ('plain', 'b', 0.4, 2000), ('agent', 'a', 0.4, 2000),
            ('agent', 'c', 0.6, 0), ('plain', 'c', 0.3, 0)]   # c: an old row without tokens
    with open(results / 'results.jsonl', 'w') as out:
        for setup, case, usd, tokens in past:
            out.write(json.dumps({'setup': setup, 'case': case, 'cost_usd': usd, 'output_tokens': tokens,
                                  'input_tokens': 10 * tokens}) + '\n')
        out.write(json.dumps({'setup': 'agent', 'case': 'b', 'cost_usd': 9.0, 'error': 'killed: test'}) + '\n')
        out.write(json.dumps({'setup': 'plain', 'case': 'a', 'cost_usd': 0.05, 'error': 'timeout',
                              'cost_estimated': True}) + '\n')   # stopped early: left out like the killed one
    (tmp / 'experiments' / 'eval-ledger.jsonl').write_text(json.dumps({'kind': 'run', 'suite': 'suite',
                                                                       'results': str(results)}) + '\n')
    se.LEDGER = tmp / 'experiments' / 'eval-ledger.jsonl'
    named = lambda name: types.SimpleNamespace(name=name)
    plan = [(named('agent'), named('b'), 1), (named('plain'), named('a'), 1), (named('new'), named('b'), 1)]
    expected = se.expectations(plan, named('suite'))
    guess, source = expected[('agent', 'b')]
    # agent is 4/3 of the cases' means on a (0.4 against 0.3) and c; c has no tokens, so only a counts for them
    check('a setup new to a case is its ratio times the case',
          source == 'setup times case' and abs(guess['usd'] - 0.4 * 4 / 3) < 1e-9
          and abs(guess['out'] - 2000 * 4 / 3) < 1e-6, f'{source} {guess}')
    check('a repeated pair is its own mean', expected[('plain', 'a')] == ({'usd': 0.2, 'out': 1000, 'in': 10000},
                                                                          'setup and case'), expected[('plain', 'a')])
    check('a setup never run is the case', expected[('new', 'b')][1] == 'case', expected[('new', 'b')])

    print(f"   {'all checks passed' if not failed else f'{len(failed)} failed'} ({tmp})")
    if not failed:
        for path in sorted(tmp.rglob('*'), reverse=True):
            path.rmdir() if path.is_dir() else path.unlink()
        tmp.rmdir()
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
