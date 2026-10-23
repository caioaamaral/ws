#!/usr/bin/env python3
"""Tests what session-eval.py does with a run's files, without a real session: the transcript moved into the
workspace's metrics store with a link left in the results (each results folder in its own place, a second call, a
move that fails, a place already taken, results outside a workspace), and a link still read once its report moved
one level deeper; and a case graded on the document its session wrote (written, not valid UTF-8, missing, a path
outside the copy). Prints one line per check and exits 1 if one fails; writes only in a temporary folder.

Usage: test-results.py   run the checks
"""

import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAMP = '2026-10-23T10-00-00'


def load():
    spec = importlib.util.spec_from_file_location('session_eval', HERE / 'session-eval.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_file(results, text):
    """A run's stream.jsonl under `results`, whose reply is `text`."""
    folder = results / STAMP / 'runs' / 'base' / 'case' / '1'
    folder.mkdir(parents=True)
    (folder / 'stream.jsonl').write_text('{"type":"result","result":"%s"}\n' % text)
    return folder / 'stream.jsonl'


def main():
    if sys.argv[1:]:
        print(__doc__.strip())
        return 0
    se = load()
    tmp = Path(tempfile.mkdtemp(prefix='test-results.'))
    failed = []

    def check(name, ok, detail=''):
        print(f"   {'ok  ' if ok else 'FAIL'} {name}" + (f': {detail}' if detail and not ok else ''))
        if not ok:
            failed.append(name)

    ws = tmp / 'ws'
    (ws / '.ws').mkdir(parents=True)
    (ws / '.ws' / 'config').write_text('[workspace]\n')
    store = ws / 'metrics' / 'raw' / 'transcripts'

    one = ws / 'repports' / 'p' / 'r' / 'suite' / 'results'
    two = ws / 'repports' / 'p' / 'r' / 'layouts' / 'suite' / 'results'
    a, b = run_file(one, 'a'), run_file(two, 'b')
    se.store_transcript(a, one)
    se.store_transcript(b, two)
    moved = store / 'repports-p-r-suite-results' / STAMP / 'runs' / 'base' / 'case' / '1' / 'stream.jsonl'
    check('the transcript moves to the store under its results folder', moved.is_file() and a.is_symlink(),
          str(sorted(store.iterdir())))
    check('two suites of the same name keep their own transcript',
          se.read_stream(a)['reply'] == 'a' and se.read_stream(b)['reply'] == 'b',
          f"{se.read_stream(a)['reply']} {se.read_stream(b)['reply']}")
    se.store_transcript(a, one)
    check('a second call changes nothing', a.is_symlink() and moved.is_file())

    taken = run_file(ws / 'repports' / 'p' / 'r' / 'suite' / 'again', 'c')
    clash = store / 'repports-p-r-suite-again' / STAMP / 'runs' / 'base' / 'case' / '1' / 'stream.jsonl'
    clash.parent.mkdir(parents=True)
    clash.write_text('{"type":"result","result":"other"}\n')
    se.store_transcript(taken, taken.parents[5])
    check('a place already taken keeps the transcript in the results',
          not taken.is_symlink() and se.read_stream(taken)['reply'] == 'c'
          and se.read_stream(clash)['reply'] == 'other')

    other = tmp / 'other'
    (other / '.ws').mkdir(parents=True)
    (other / '.ws' / 'config').write_text('[workspace]\n')
    (other / 'metrics').write_text('')   # a file where the store's folder goes
    stuck = run_file(other / 'results', 'd')
    try:
        se.store_transcript(stuck, other / 'results')
        check('a move that fails keeps the transcript, without an error', not stuck.is_symlink() and stuck.is_file())
    except OSError as error:
        check('a move that fails keeps the transcript, without an error', False, repr(error))

    outside = run_file(tmp / 'outside' / 'results', 'e')
    se.store_transcript(outside, tmp / 'outside' / 'results')
    check('results outside a workspace keep their file', outside.is_file() and not outside.is_symlink())

    (ws / 'archived' / 'repports' / 'p').mkdir(parents=True)
    shutil.move(ws / 'repports' / 'p' / 'r', ws / 'archived' / 'repports' / 'p' / 'r')
    archived = ws / 'archived' / 'repports' / 'p' / 'r' / 'suite' / 'results' / STAMP / 'runs' / 'base' / 'case' / '1'
    link = archived / 'stream.jsonl'
    check('a link whose report moved one level deeper is still read',
          not link.exists() and se.read_stream(link)['reply'] == 'a', os.readlink(link))

    suite = tmp / 'suite'
    case = suite / 'cases' / 'doc'
    case.mkdir(parents=True)
    (case / 'prompt.md').write_text('write it')
    (case / 'case.conf').write_text('[case]\n\tdocument = out.md\n[check "no-todo"]\n\treply-not = TODO\n')
    out = suite / 'results' / STAMP
    out.mkdir(parents=True)
    (out / 'run.json').write_text(json.dumps({'suite': str(suite)}))
    rows = []
    for n, document in ((1, None), (2, b'done'), (3, b'TODO \xff')):
        folder = out / 'runs' / 'base' / 'doc' / str(n)
        folder.mkdir(parents=True)
        (folder / 'stream.jsonl').write_text('{"type":"result","result":"I could not write it. Done"}\n')
        if document is not None:
            (folder / 'document.md').write_bytes(document)
        rows.append(json.dumps({'setup': 'base', 'case': 'doc', 'run': n, 'score': None, 'checks': {}, 'skills': [],
                                'start_tokens': 0, 'input_tokens': 0, 'output_tokens': 0, 'cost_usd': 0,
                                'judge_cost_usd': 0, 'five_hour': None, 'seven_day': None}))
    (out / 'results.jsonl').write_text('\n'.join(rows) + '\n')
    se.grade_all(out, 1)
    graded = {r['run']: r for r in map(json.loads, open(out / 'results.jsonl'))}
    check('a run that wrote no document fails its checks and is marked',
          graded[1]['score'] == 0 and graded[1]['checks'] == {'no-todo': False}
          and graded[1].get('document') == 'missing', graded[1])
    check('a written document is graded, not the reply', graded[2]['score'] == 1 and 'document' not in graded[2],
          graded[2])
    check('a document not in UTF-8 is graded too', graded[3]['score'] == 0, graded[3])
    (case / 'case.conf').write_text('[case]\n\tdocument = ../../out.md\n')
    try:
        se.Case(case)
        check('a document outside the workspace copy is refused', False, 'accepted')
    except SystemExit as stop:
        check('a document outside the workspace copy is refused', 'inside the workspace copy' in str(stop), str(stop))

    print(f"   {'all checks passed' if not failed else f'{len(failed)} failed'} ({tmp})")
    if not failed:
        shutil.rmtree(tmp)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
