"""Tests of claude-metrics on the fixture in tests/fixture/: a fork with an inherited setup, a reply written as two
lines, a subagent, a peer's message, a compaction, status line readings, OpenTelemetry events, `ws` events and one
eval run. Run: python3 -m unittest discover -s tools/claude-metrics/tests
"""
import csv
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))

from claude_metrics import build, copy, datasets, otel, record, timeline  # noqa: E402

FORK = 'f0000000-0000-0000-0000-000000000001'


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(HERE / 'fixture', self.tmp, dirs_exist_ok=True)
        self.env = dict(os.environ)
        os.environ.update(WS_HOME=str(self.tmp / 'ws'), CLAUDE_METRICS_ROOT=str(self.tmp / 'metrics'),
                          XDG_RUNTIME_DIR=str(self.tmp / 'run'), WS_GLOBAL_CONFIG=str(self.tmp / 'no-config'))
        os.environ.pop('WS_TARGET', None)
        os.environ.pop('WS_ACTIVE', None)
        os.environ.pop('CLAUDE_PROJECT_DIR', None)
        (self.tmp / 'run').mkdir()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.tmp)

    def build(self, name='m.sqlite'):
        out, _ = build.build(self.tmp / name)
        return sqlite3.connect(out)


class BuildTest(Fixture):
    def test_reply_tokens_counted_once_per_message(self):
        db = self.build()
        replies = db.execute("SELECT msg_id, output_tokens FROM messages WHERE msg_id='msg_r1'").fetchall()
        self.assertEqual(replies, [('msg_r1', 40)])

    def test_fork_own_part_from_ws_event(self):
        db = self.build()
        rows = db.execute('SELECT turn, trigger, sender, inherited FROM turns ORDER BY turn').fetchall()
        self.assertEqual(rows, [(1, 'sdk', 'ws', 1), (2, 'user', 'user', 0), (3, 'peer', 'demo:other', 0),
                                (4, 'user', 'user', 0)])
        name, goal, own_line = db.execute('SELECT name, goal, own_from_line FROM sessions').fetchone()
        self.assertEqual((name, goal, own_line), ('demo:task', 'Do the task', 3))

    def test_fork_own_part_from_registry_without_ws_event(self):
        for path in (self.tmp / 'metrics' / 'raw' / 'ws').iterdir():
            path.unlink()
        db = self.build()
        inherited = db.execute('SELECT inherited FROM turns ORDER BY turn').fetchall()
        self.assertEqual([i for (i,) in inherited], [1, 0, 0, 0])

    def test_rename_and_rm_events_keep_the_latest_name(self):
        path = next((self.tmp / 'metrics' / 'raw' / 'ws').iterdir())
        with open(path, 'a') as f:
            f.write(json.dumps({'time': '2026-10-16T12:11:00.000Z', 'event': 'rename', 'session': FORK,
                                'name': 'demo:renamed', 'old_name': 'demo:task', 'workspace': 'demo'}) + '\n')
            f.write(json.dumps({'time': '2026-10-16T12:12:00.000Z', 'event': 'rm', 'session': FORK,
                                'name': 'demo:renamed', 'workspace': 'demo', 'started': True}) + '\n')
        db = self.build()
        self.assertEqual(db.execute('SELECT name, own_from_line FROM sessions').fetchone(), ('demo:renamed', 3))

    def test_turn_adds_its_subagent_and_tools(self):
        db = self.build()
        row = db.execute('SELECT replies, tool_calls, subagents, output_tokens, cost_usd, five_hour_before, '
                         'five_hour_after, context_end FROM turns WHERE turn=2').fetchone()
        self.assertEqual(row[:4], (3, 3, 1, 40 + 25 + 25 + 50 + 50))
        self.assertAlmostEqual(row[4], 0.012)
        self.assertEqual(row[5:], (40, 42, 1 + 6200 + 300))

    def test_queued_messages_do_not_start_turns(self):
        db = self.build()
        kinds = db.execute("SELECT kind FROM messages WHERE kind LIKE 'queued_%'").fetchall()
        self.assertEqual(kinds, [('queued_notification',)])
        self.assertEqual(db.execute('SELECT COUNT(*) FROM turns').fetchone()[0], 4)

    def test_compaction_and_cost_state(self):
        db = self.build()
        self.assertEqual(db.execute('SELECT trigger, pre_tokens, post_tokens, inherited FROM compactions').fetchall(),
                         [('manual', 6500, 900, 0)])
        self.assertEqual(db.execute('SELECT cost_usd_reported FROM sessions').fetchone()[0], 0.42)

    def test_eval_runs_kept_apart(self):
        db = self.build()
        self.assertEqual(db.execute('SELECT session_id, replies, cost_usd FROM eval_runs').fetchall(),
                         [('e1', 1, 0.16)])
        self.assertEqual(db.execute('SELECT five_hour FROM eval_usage').fetchall(), [(27.0,)])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions WHERE session_id='e1'").fetchone()[0], 0)

    def test_second_build_gives_the_same_tables(self):
        first, second = self.build('a.sqlite'), self.build('b.sqlite')
        self.assertEqual(list(first.iterdump()), list(second.iterdump()))


    def test_two_builds_at_once_each_publish_a_whole_database(self):
        out, errors = self.tmp / 'd' / 'm.sqlite', []

        def run():
            try:
                build.build(out)
            except Exception as error:
                errors.append(error)
        threads = [threading.Thread(target=run) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(sqlite3.connect(out).execute('SELECT COUNT(*) FROM turns').fetchone()[0], 4)
        self.assertEqual(sorted(p.name for p in out.parent.iterdir()), ['m.sqlite'])

    def test_failed_build_leaves_no_file(self):
        load = build.Builder.load_transcripts
        build.Builder.load_transcripts = lambda self, roots: 1 / 0
        try:
            with self.assertRaises(ZeroDivisionError):
                build.build(self.tmp / 'd' / 'm.sqlite')
        finally:
            build.Builder.load_transcripts = load
        self.assertEqual(list((self.tmp / 'd').iterdir()), [])


class TimelineAndDatasetsTest(Fixture):
    def test_timeline_in_time_order_without_text(self):
        db = self.build()
        events = timeline.events(db, FORK)
        self.assertEqual((events[0]['kind'], events[0]['event']), ('ws', 'fork'))
        times = [e['time'] for e in events]
        self.assertEqual(times, sorted(times))
        self.assertNotIn('Wrap up', json.dumps(events))
        kinds = {e['kind'] for e in events}
        self.assertTrue({'prompt', 'reply', 'tool', 'subagent_start', 'compaction', 'ws', 'usage'} <= kinds)

    def test_timeline_written_per_session(self):
        db_path = build.build(self.tmp / 'm.sqlite')[0]
        self.assertEqual(timeline.write_all(db_path), 1)
        self.assertTrue((self.tmp / 'metrics' / 'derived' / 'sessions' / 'demo-task.jsonl').is_file())

    def test_timeline_of_a_name_used_twice_keeps_both(self):
        db_path = build.build(self.tmp / 'm.sqlite')[0]
        db = sqlite3.connect(db_path)
        db.execute("INSERT INTO sessions (session_id, name, metrics) SELECT 'other-session', name, metrics FROM sessions "
                   "WHERE name = 'demo:task'")
        db.commit()
        db.close()
        self.assertEqual(timeline.write_all(db_path), 2)
        names = sorted(p.name for p in (self.tmp / 'metrics' / 'derived' / 'sessions').iterdir())
        self.assertEqual(len(names), 2)
        self.assertIn('demo-task-other-se.jsonl', names)

    def test_timeline_of_a_renamed_session_leaves_no_old_file(self):
        db_path = build.build(self.tmp / 'm.sqlite')[0]
        timeline.write_all(db_path)
        db = sqlite3.connect(db_path)
        db.execute("UPDATE sessions SET name = 'demo:renamed'")
        db.commit()
        db.close()
        self.assertEqual(timeline.write_all(db_path), 1)
        folder = self.tmp / 'metrics' / 'derived' / 'sessions'
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['demo-renamed.jsonl'])
        self.assertEqual(sorted(p.name for p in folder.parent.iterdir() if p.name.startswith('.')), [])

    def test_timeline_of_names_mapping_to_one_file_keeps_both(self):
        db_path = build.build(self.tmp / 'm.sqlite')[0]
        db = sqlite3.connect(db_path)
        db.execute("INSERT INTO sessions (session_id, name, metrics) SELECT 'other-session', 'demo-task', metrics "
                   "FROM sessions WHERE name = 'demo:task'")
        db.commit()
        db.close()
        self.assertEqual(timeline.write_all(db_path), 2)
        names = sorted(p.name for p in (self.tmp / 'metrics' / 'derived' / 'sessions').iterdir())
        self.assertEqual(names, [f'demo-task-{FORK[:8]}.jsonl', 'demo-task-other-se.jsonl'])

    def test_handoff_outcomes(self):
        db_path = build.build(self.tmp / 'm.sqlite')[0]
        out, rows = datasets.export('handoff_outcomes', db_path, self.tmp / 'h.csv')
        with open(out) as f:
            row = next(csv.DictReader(f))
        self.assertEqual(rows, 1)
        self.assertEqual((row['turns'], row['user_turns'], row['peer_turns'], row['compactions']), ('3', '2', '1', '1'))
        self.assertEqual(row['done'], '2026-10-16T12:10:06.000Z')
        self.assertEqual((row['five_hour_start'], row['five_hour_end']), ('40.0', '43.0'))

    def test_context_curves(self):
        db_path = build.build(self.tmp / 'm.sqlite')[0]
        out, rows = datasets.export('context_curves', db_path, self.tmp / 'c.csv')
        with open(out) as f:
            kinds = [r['kind'] for r in csv.DictReader(f)]
        self.assertEqual(kinds.count('compaction'), 1)
        self.assertEqual(kinds.count('reply'), 5)


class RecordTest(Fixture):
    def hook(self, data):
        record.hook(io.StringIO(json.dumps(data)))

    def lines(self, source):
        folder = self.tmp / 'metrics' / 'raw' / source
        return [json.loads(line) for path in sorted(folder.glob('*.jsonl')) for line in path.read_text().splitlines()]

    def test_hook_records_the_status_cache_when_it_changed(self):
        for path in (self.tmp / 'metrics' / 'raw' / 'statusline').iterdir():
            path.unlink()
        cache = record.status_cache('s')
        cache.parent.mkdir(parents=True)
        data = {'session_id': 's', 'model': {'id': 'm'}, 'cost': {'total_duration_ms': 1},
                'rate_limits': {'five_hour': {'used_percentage': 42}}}
        event = {'hook_event_name': 'UserPromptSubmit', 'session_id': 's'}
        self.hook(event)
        self.assertEqual(self.lines('statusline'), [])
        cache.write_text(json.dumps(data))
        os.utime(cache, (1760000000.25, 1760000000.25))
        self.hook(event)
        data['cost']['total_duration_ms'] = 2
        cache.write_text(json.dumps(data))
        self.hook(event)
        data['rate_limits']['five_hour']['used_percentage'] = 43
        cache.write_text(json.dumps(data))
        self.hook(event)
        lines = self.lines('statusline')
        self.assertEqual([r['rate_limits']['five_hour']['used_percentage'] for r in lines], [42, 43])
        self.assertEqual(lines[0]['time'], '2025-10-09T08:53:20.250Z')

    def test_status_reading_tried_again_after_a_failed_append(self):
        cache = record.status_cache('s')
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'session_id': 's', 'rate_limits': {'five_hour': {'used_percentage': 7}}}))
        append = record.common.append

        def failing(metrics, source, rec):
            if source == 'statusline':
                raise OSError('disk full')
            return append(metrics, source, rec)
        record.common.append = failing
        try:
            self.hook({'hook_event_name': 'Stop', 'session_id': 's'})
        finally:
            record.common.append = append
        self.hook({'hook_event_name': 'UserPromptSubmit', 'session_id': 's'})
        self.assertIn(7, [r['rate_limits']['five_hour']['used_percentage'] for r in self.lines('statusline')])

    def test_hook_keeps_no_prompt_text(self):
        # The events the ws plugin hooks (ci/jobs/claude-metrics.sh runs its hooks.json on the same input).
        events = ('SessionStart', 'UserPromptSubmit', 'Stop', 'StopFailure', 'SubagentStart', 'SubagentStop',
                  'PreCompact', 'PostCompact', 'Notification', 'SessionEnd')
        transcript = self.tmp / 'projects' / '-p' / 's1.jsonl'
        transcript.parent.mkdir(parents=True)
        transcript.write_text('{"type":"user"}\n')
        # Every free-text field of the hooks reference, and one no Claude Code has yet.
        secret = {'prompt': 'my secret', 'custom_instructions': 'keep my secret', 'compact_summary': 'my secret summary',
                  'error_details': 'my secret error', 'last_assistant_message': 'my secret reply',
                  'message': 'my secret notification', 'title': 'my secret title', 'tool_input': {'command': 'my secret'},
                  'tool_response': ['my secret'], 'a_field_from_later': 'my secret'}
        for event in events:
            self.hook({'hook_event_name': event, 'session_id': 's1', 'transcript_path': str(transcript),
                       'trigger': 'manual', 'stop_hook_active': False, **secret})
        lines = [r for r in self.lines('hooks') if r['session'] == 's1']
        self.assertEqual(sorted(r['event'] for r in lines), sorted(events))
        self.assertNotIn('my secret', json.dumps(lines))
        self.assertEqual((lines[0]['prompt_chars'], lines[0]['compact_summary_chars'], lines[0]['trigger'],
                          lines[0]['stop_hook_active']), (9, 17, 'manual', False))
        copied = self.tmp / 'metrics' / 'raw' / 'transcripts' / '-p' / 's1.jsonl'
        for _ in range(100):  # the copy runs detached from the hook
            if copied.is_file():
                break
            time.sleep(0.05)
        self.assertTrue(copied.is_file())

    def test_hook_returns_before_the_copy(self):
        spawned = []
        spawn = record.os.posix_spawn
        record.os.posix_spawn = lambda *args, **kwargs: spawned.append((args, kwargs))
        try:
            self.hook({'hook_event_name': 'PreCompact', 'session_id': 's1', 'transcript_path': '/nowhere.jsonl'})
        finally:
            record.os.posix_spawn = spawn
        self.assertEqual(len(spawned), 1)
        self.assertTrue(spawned[0][1]['setsid'])
        self.assertEqual([action[1:3] for action in spawned[0][1]['file_actions']],
                         [(0, os.devnull), (1, os.devnull), (2, os.devnull)])

    def test_status_reading_recorded_once_by_hooks_at_once(self):
        for path in (self.tmp / 'metrics' / 'raw' / 'statusline').iterdir():
            path.unlink()
        cache = record.status_cache('s')
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'session_id': 's', 'rate_limits': {'five_hour': {'used_percentage': 9}}}))
        metrics = self.tmp / 'metrics'
        results = []
        threads = [threading.Thread(target=lambda: results.append(record.record_status('s', metrics)))
                   for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count(True), 1)
        self.assertEqual(len(self.lines('statusline')), 1)

    def test_copy_replaces_only_when_grown(self):
        source = self.tmp / 'p' / 's.jsonl'
        source.parent.mkdir()
        source.write_text('a\n')
        dest = self.tmp / 'metrics' / 'raw' / 'transcripts' / 'p' / 's.jsonl'
        self.assertEqual(copy.copy_transcript(source, self.tmp / 'metrics'), 1)
        self.assertEqual(copy.copy_transcript(source, self.tmp / 'metrics'), 0)
        source.write_text('a\nb\n')
        self.assertEqual(copy.copy_transcript(source, self.tmp / 'metrics'), 1)
        self.assertEqual(dest.read_text(), 'a\nb\n')

    def test_copy_one_session(self):
        projects = self.tmp / 'projects' / '-p'
        projects.mkdir(parents=True)
        for sid in ('s1', 's2'):
            (projects / f'{sid}.jsonl').write_text(json.dumps({'cwd': str(self.tmp / 'ws')}) + '\n')
        self.assertEqual(copy.copy_transcripts(projects.parent, session='s1'), 1)
        copied = self.tmp / 'metrics' / 'raw' / 'transcripts' / '-p'
        self.assertEqual(sorted(p.name for p in copied.iterdir()), ['s1.jsonl'])

    def test_copy_docs_new_copy_on_change(self):
        doc = self.tmp / 'ws' / 'plans' / 'x.trailer.md'
        doc.parent.mkdir(parents=True)
        doc.write_text('one')
        self.assertEqual(copy.copy_docs(), 1)
        self.assertEqual(copy.copy_docs(), 0)
        doc.write_text('two')
        os.utime(doc, (1e9, 1e9 + 10))
        self.assertEqual(copy.copy_docs(), 1)
        self.assertEqual(len(list((self.tmp / 'metrics' / 'raw' / 'docs' / 'plans' / 'x.trailer.md').iterdir())), 2)
        doc.write_text('one')
        os.utime(doc, (1e9, 1e9 + 20))
        self.assertEqual(copy.copy_docs(), 1, 'back to an earlier content: a change too')

    def test_otel_drops_account_ids(self):
        body = {'resourceLogs': [{'resource': {'attributes': [{'key': 'service.version',
                                                               'value': {'stringValue': '2.1.301'}}]},
                                  'scopeLogs': [{'logRecords': [{'attributes': [
                                      {'key': 'event.name', 'value': {'stringValue': 'api_request'}},
                                      {'key': 'user.account_uuid', 'value': {'stringValue': 'secret'}},
                                      {'key': 'organization.id', 'value': {'stringValue': 'secret'}},
                                      {'key': 'query_source', 'value': {'stringValue': 'compact'}},
                                      {'key': 'input_tokens', 'value': {'intValue': '12'}}]},
                                      {'attributes': [{'key': 'event.name', 'value': {'stringValue': 'tool_result'}}]}]}]}]}
        events = list(otel.events_of(body))
        self.assertEqual(len(events), 1)
        self.assertNotIn('secret', json.dumps(events))
        self.assertEqual((events[0]['query_source'], events[0]['input_tokens'], events[0]['service.version']),
                         ('compact', 12, '2.1.301'))


if __name__ == '__main__':
    unittest.main()
