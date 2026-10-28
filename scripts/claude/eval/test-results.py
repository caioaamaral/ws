#!/usr/bin/env python3
"""Tests what session-eval.py does with a run's files, without a real session: the transcript moved into the
workspace's metrics store with a link left in the results (each results folder in its own place, a second call, a
move that fails, a place already taken, results outside a workspace), and a link still read once its report moved
one level deeper; a case graded on the document its session wrote (written, not valid UTF-8, missing, a path
outside the copy); and the saved state, which follows the tooling's links and copies every other link as a link, a
broken one too. Prints one line per check and exits 1 if one fails; writes only in a temporary folder.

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

    # the saved state follows the tooling's links only; every other link is copied as a link, a broken one too
    se.HOME = tmp / 'home'
    se.WS_HOME = se.HOME / 'ws'
    (se.WS_HOME / '.ws').mkdir(parents=True)
    (se.WS_HOME / '.claude').mkdir()
    (se.HOME / 'tool' / 'bin').mkdir(parents=True)
    (se.HOME / 'tool' / 'bin' / 'ws').write_text('tool\n')
    (se.HOME / 'tool' / 'plugins' / 'ws').mkdir(parents=True)
    (se.HOME / 'tool' / 'plugins' / 'ws' / 'plugin.json').write_text('{}\n')
    (se.WS_HOME / 'bin').symlink_to('../tool/bin')
    (se.WS_HOME / '.claude' / 'plugins').symlink_to('../../tool/plugins')
    (se.HOME / 'lab' / 'plans').mkdir(parents=True)
    (se.HOME / 'lab' / 'plans' / 'big.md').write_text('a workspace\'s plan\n')
    (se.WS_HOME / 'plans' / 'group').mkdir(parents=True)
    (se.WS_HOME / 'plans' / 'README.md').write_text('# Plans\n')
    (se.WS_HOME / 'plans' / 'group' / 'lab').symlink_to('../../../lab/plans')
    (se.HOME / 'lab' / 'repports' / 'run').mkdir(parents=True)
    (se.WS_HOME / 'experiments' / 'hub-1.own' / 'sandbox').mkdir(parents=True)
    (se.WS_HOME / 'experiments' / 'hub-1.own' / 'README.md').write_text('# Own\n')
    (se.WS_HOME / 'experiments' / 'hub-1.own' / 'sandbox' / 'tool').symlink_to('../../../../tool/bin')
    (se.WS_HOME / 'experiments' / 'lab.run[1]').symlink_to('../../lab/repports/run')
    (se.WS_HOME / 'whiteboards' / 'lab-topic').mkdir(parents=True)
    (se.WS_HOME / 'whiteboards' / 'lab-topic' / 'plan.md').symlink_to('../../../lab/plans/archived.md')
    (se.WS_HOME / 'whiteboards' / 'lab-topic' / 'big.md').symlink_to(se.HOME / 'lab' / 'plans' / 'big.md')
    (se.WS_HOME / 'whiteboards' / 'lab-topic' / 'hosts').symlink_to('/etc/hosts')
    (se.WS_HOME / 'lab' / '.ws').mkdir(parents=True)
    (se.WS_HOME / 'lab' / 'README.md').write_text('# Lab\n')
    (se.WS_HOME / 'lab' / 'plan.md').symlink_to('../../lab/plans/big.md')
    saved = tmp / 'saved'
    se.save_state(saved, {'hub-1': se.WS_HOME, 'lab': se.WS_HOME / 'lab'})
    copy = saved / 'ws'
    listed = (copy / 'links.txt').read_text()
    check('the snapshot keeps the tooling a link points to',
          (copy / 'bin' / 'ws').is_file() and not (copy / 'bin').is_symlink())
    check('the snapshot keeps the plugins .claude/plugins points to',
          (copy / '.claude' / 'plugins' / 'ws' / 'plugin.json').is_file())
    check('links.txt records the tooling\'s links', 'bin -> ../tool/bin' in listed
          and '.claude/plugins -> ../../tool/plugins' in listed, listed)
    check('the snapshot keeps the instance\'s own files in a link folder', (copy / 'plans' / 'README.md').is_file())
    lab = copy / 'plans' / 'group' / 'lab'
    check('the instance\'s links are copied as links, not followed',
          lab.is_symlink() and os.readlink(lab) == '../../../lab/plans' and not (lab / 'big.md').exists(),
          sorted(str(p.relative_to(copy)) for p in copy.rglob('*')))
    check('links.txt records the instance\'s links', 'plans/group/lab -> ../../../lab/plans' in listed, listed)
    check('a link with brackets in its name is copied as a link',
          (copy / 'experiments' / 'lab.run[1]').is_symlink() and 'experiments/lab.run[1] -> ' in listed, listed)
    check('the instance\'s own experiment is kept, its sandbox left out',
          (copy / 'experiments' / 'hub-1.own' / 'README.md').is_file() and 'sandbox' not in listed, listed)
    board = copy / 'whiteboards' / 'lab-topic' / 'plan.md'
    check('a broken link is copied as a link and recorded',
          board.is_symlink() and 'whiteboards/lab-topic/plan.md -> ../../../lab/plans/archived.md' in listed, listed)
    absolute = copy / 'whiteboards' / 'lab-topic' / 'big.md'
    check('an absolute link below the home folder becomes relative, to the same place in the copy',
          absolute.is_symlink() and os.readlink(absolute) == '../../../lab/plans/big.md'
          and f'whiteboards/lab-topic/big.md -> {se.HOME}/lab/plans/big.md' in listed, (os.readlink(absolute), listed))
    check('an absolute link outside the home folder is kept as it is',
          os.readlink(copy / 'whiteboards' / 'lab-topic' / 'hosts') == '/etc/hosts', listed)
    check('links.txt records the workspaces\' links too', 'lab/plan.md -> ../../lab/plans/big.md' in listed, listed)
    shutil.rmtree(se.WS_HOME / 'experiments')
    (se.WS_HOME / 'experiments').symlink_to('../lab/repports')
    shutil.rmtree(saved)
    se.save_state(saved, {'hub-1': se.WS_HOME})
    check('a link folder that is itself a link is copied as a link',
          (copy / 'experiments').is_symlink() and 'experiments -> ../lab/repports' in (copy / 'links.txt').read_text(),
          (copy / 'links.txt').read_text())

    print(f"   {'all checks passed' if not failed else f'{len(failed)} failed'} ({tmp})")
    if not failed:
        shutil.rmtree(tmp)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
