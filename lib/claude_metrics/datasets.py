"""`claude-metrics export <dataset>`: views made for one question each, exported as CSV.

Each dataset is one SQL query on `derived/metrics.sqlite`; its columns are described in the tool's README.
"""
import csv
import sqlite3
from datetime import date
from pathlib import Path

from . import common

DATASETS = {
    # How good was a handoff? One row per session started from a handoff: what it took to reach its end.
    'handoff_outcomes': """
        WITH own AS (SELECT * FROM turns WHERE inherited = 0),
        per AS (
          SELECT s.session_id,
            SUM(o.trigger = 'user') AS user_turns, SUM(o.trigger = 'peer') AS peer_turns,
            SUM(o.trigger IN ('agent', 'notification')) AS background_turns, COUNT(o.turn) AS turns,
            SUM(o.replies) AS replies, SUM(o.tool_calls) AS tool_calls, SUM(o.subagents) AS subagents,
            SUM(o.input_tokens) AS input_tokens, SUM(o.output_tokens) AS output_tokens,
            SUM(o.cache_read_tokens) AS cache_read_tokens, SUM(o.cache_write_tokens) AS cache_write_tokens,
            SUM(o.cost_usd) AS cost_usd_otel, MIN(o.start_time) AS first_prompt, MAX(o.end_time) AS last_reply,
            MIN(CASE WHEN o.trigger = 'user' THEN o.turn END) AS first_user_turn
          FROM sessions s LEFT JOIN own o ON o.session_id = s.session_id GROUP BY s.session_id)
        SELECT s.handoff, s.workspace, s.name, s.session_id, s.goal, s.own_from_time AS forked,
          p.first_prompt, p.last_reply,
          ROUND((julianday(p.last_reply) - julianday(p.first_prompt)) * 1440, 1) AS wall_minutes,
          (SELECT ROUND(SUM(julianday(t.end_time) - julianday(t.start_time)) * 1440, 1) FROM own t
            WHERE t.session_id = s.session_id) AS active_minutes,
          p.turns, p.user_turns, p.peer_turns, p.background_turns, p.replies, p.tool_calls, p.subagents,
          p.input_tokens, p.output_tokens, p.cache_read_tokens, p.cache_write_tokens, p.cost_usd_otel,
          (SELECT COUNT(*) FROM compactions c WHERE c.session_id = s.session_id AND c.inherited = 0) AS compactions,
          (SELECT MAX(t.context_end) FROM own t WHERE t.session_id = s.session_id) AS context_max,
          (SELECT m.context_tokens FROM messages m WHERE m.session_id = s.session_id AND m.role = 'assistant'
            AND m.agent_id IS NULL AND m.inherited = 0 ORDER BY m.time LIMIT 1) AS context_first,
          (SELECT t.tool_calls FROM own t WHERE t.session_id = s.session_id ORDER BY t.turn LIMIT 1)
            AS first_turn_tool_calls,
          (SELECT COUNT(*) FROM tool_calls c WHERE c.session_id = s.session_id
            AND c.turn = (SELECT MIN(o.turn) FROM own o WHERE o.session_id = s.session_id)
            AND (c.name IN ('Read', 'Grep', 'Glob') OR (c.name = 'Bash' AND c.target IN
              ('cat', 'grep', 'rg', 'find', 'ls', 'head', 'tail', 'sed', 'git', 'wc')))) AS first_turn_lookups,
          (SELECT ROUND((julianday(t.end_time) - julianday(t.start_time)) * 1440, 1) FROM own t
            WHERE t.session_id = s.session_id ORDER BY t.turn LIMIT 1) AS first_turn_minutes,
          (SELECT MIN(e.time) FROM ws_events e WHERE e.session_id = s.session_id AND e.event = 'done') AS done,
          (SELECT t.five_hour_before FROM own t WHERE t.session_id = s.session_id ORDER BY t.turn LIMIT 1)
            AS five_hour_start,
          (SELECT u.five_hour FROM usage_samples u WHERE u.session_id = s.session_id AND u.five_hour IS NOT NULL
            ORDER BY u.time DESC LIMIT 1) AS five_hour_end,
          s.model, s.version
        FROM sessions s JOIN per p ON p.session_id = s.session_id
        WHERE s.handoff IS NOT NULL
        ORDER BY p.first_prompt""",
    # Where does a session's context go? One row per main-thread reply and per compaction, own part only.
    'context_curves': """
        SELECT s.name, s.workspace, s.session_id, m.time, 'reply' AS kind, m.turn,
          ROUND((julianday(m.time) - julianday(s.own_first_time)) * 1440, 2) AS minutes,
          m.context_tokens, m.input_tokens, m.cache_read_tokens, m.cache_write_tokens, m.output_tokens,
          NULL AS pre_tokens, NULL AS post_tokens, m.model
        FROM messages m JOIN sessions s ON s.session_id = m.session_id
        WHERE m.role = 'assistant' AND m.agent_id IS NULL AND m.inherited = 0 AND m.model != '<synthetic>'
        UNION ALL
        SELECT s.name, s.workspace, s.session_id, c.time, 'compaction', NULL,
          ROUND((julianday(c.time) - julianday(s.own_first_time)) * 1440, 2), c.post_tokens, NULL, NULL, NULL,
          NULL, c.pre_tokens, c.post_tokens, NULL
        FROM compactions c JOIN sessions s ON s.session_id = c.session_id
        WHERE c.inherited = 0
        ORDER BY 3, 4""",
    # What did each session spend of the plan? One row per session: its tokens priced by kind, the estimate of its
    # points in each window, and what the readings measured while it ran (all sessions together).
    'plan_usage': """
        SELECT s.name, s.workspace, s.session_id, s.own_first_time AS first_time, s.last_time, u.replies, u.unpriced,
          ROUND(u.usd_output + u.usd_cache_read + u.usd_write, 4) AS usd, u.usd_output, u.usd_cache_read, u.usd_write,
          u.five_hour_points, u.seven_day_points, u.first_reading, u.last_reading, u.five_hour_rise, u.own_share,
          (SELECT learning FROM usage_fit WHERE target = 'five_hour') AS learning
        FROM session_usage u JOIN sessions s USING (session_id)
        WHERE u.replies > 0
        ORDER BY s.last_time""",
}


def export(name, db_path=None, out=None):
    if name not in DATASETS:
        raise SystemExit(f"claude-metrics: no dataset {name!r} (known: {', '.join(DATASETS)})")
    db_path = Path(db_path) if db_path else common.instance_metrics() / 'derived' / 'metrics.sqlite'
    out = Path(out) if out else db_path.parent / 'exports' / f'{name}-{date.today():%Y-%m-%d}.csv'
    out.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(db_path)
    cursor = db.execute(DATASETS[name])
    with open(out, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow([c[0] for c in cursor.description])
        rows = 0
        for row in cursor:
            writer.writerow(row)
            rows += 1
    db.close()
    return out, rows
