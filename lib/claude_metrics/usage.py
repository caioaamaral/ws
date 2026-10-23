"""The plan's usage: what each session spent of the 5-hour and 7-day windows, estimated from its tokens.

The status line's figures are the account's, in whole points, and every session counts in them at once, so no reading
says what one session spent. The estimate prices each reply's tokens by kind (output, cache reads, input and cache
writes), and fits from the readings how many points a USD of each kind is worth: a reading `r` says the window's spend
up to that moment lies between `r` and `r + 1`, so the weights are those whose spend falls inside the most readings
(interval regression, weights kept at zero or more). A session's share is then its own tokens times the weights,
whatever else ran with it. What it misses: the eval harness's headless runs and claude.ai spend from the same windows
with no reply here, so a reading far above the fit is left out as spent elsewhere. A transcript is copied only at the
end of its session, at a compaction or at wrap-up, while the readings are recorded live: a reading is left out of the
fit while a session that ran in its window has replies not copied yet, so it never meets a spend that is missing.
"""
import bisect
from datetime import datetime, timedelta, timezone

from .common import ts, when

# USD per million tokens (input, output, cache read) of the API, by model id prefix, the longest that matches; a
# cache write costs 1.25 times the input for 5 minutes, twice for an hour. A model matching none is counted unpriced.
PRICES = {
    'claude-fable-5': (10.0, 50.0, 0.25), 'claude-mythos-5': (10.0, 50.0, 0.25),
    'claude-opus-5-5': (4.0, 20.0, 0.20), 'claude-opus-5': (5.0, 25.0, 0.50),
    'claude-opus-4': (15.0, 75.0, 1.50), 'claude-opus-4-5': (5.0, 25.0, 0.50), 'claude-opus-4-6': (5.0, 25.0, 0.50),
    'claude-opus-4-7': (5.0, 25.0, 0.50), 'claude-opus-4-8': (5.0, 25.0, 0.50),
    'claude-sonnet-5': (2.0, 10.0, 0.20), 'claude-sonnet-4': (3.0, 15.0, 0.30),
    'claude-haiku-5-5': (0.10, 0.50, 0.01), 'claude-haiku-4-5': (1.0, 5.0, 0.10),
}
KINDS = ('output', 'cache_read', 'write')  # 'write': input and cache writes, priced alike and a few tokens of input
WINDOWS = {'five_hour': timedelta(hours=5), 'seven_day': timedelta(days=7)}
FIT_DAYS = 7          # the readings the fit reads, back from the latest
LEARNING_DAYS = 7     # under this many days of readings the estimate is still learning
# A reading this many points above the fit is spent elsewhere (claude.ai, another machine); a 7-day point is worth
# about eight 5-hour points, so one is already a lot of spend.
OTHER_SPEND = {'five_hour': 2.0, 'seven_day': 1.0}
COPY_LAG = timedelta(minutes=10)  # a reading this long after a session's last copied reply: its transcript is behind

SCHEMA = """
CREATE TABLE usage_fit (
  target TEXT PRIMARY KEY, fitted_at TEXT, since TEXT, days REAL, readings INTEGER, dropped INTEGER, uncopied INTEGER,
  w_output REAL, w_cache_read REAL, w_write REAL, inside REAL, learning INTEGER);
CREATE TABLE session_usage (
  session_id TEXT PRIMARY KEY, replies INTEGER, unpriced INTEGER, usd_output REAL, usd_cache_read REAL,
  usd_write REAL, five_hour_points REAL, seven_day_points REAL, first_reading TEXT, last_reading TEXT,
  five_hour_rise REAL, own_share REAL);
"""


def price(model):
    matches = [prefix for prefix in PRICES if model and model.startswith(prefix)]
    return PRICES[max(matches, key=len)] if matches else None


def usd(model, input_tokens, output_tokens, cache_read, cache_write, cache_write_1h=0):
    """A reply's API-equivalent cost by kind, or None for a model of unknown price."""
    p = price(model)
    if not p:
        return None
    hour = cache_write_1h or 0
    five_minutes = max((cache_write or 0) - hour, 0)
    return ((output_tokens or 0) * p[1] / 1e6, (cache_read or 0) * p[2] / 1e6,
            ((input_tokens or 0) + five_minutes * 1.25 + hour * 2) * p[0] / 1e6)


TOKENS = 'model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cache_write_1h_tokens'


class Spend:
    """Every reply of every session, as a running sum of USD by kind, to read the spend between two moments."""

    def __init__(self, db):
        self.times, self.sums = [], [(0.0, 0.0, 0.0)]
        for time, *tokens in db.execute(
                f"SELECT time, {TOKENS} FROM messages "
                "WHERE role = 'assistant' AND inherited = 0 AND time IS NOT NULL ORDER BY time"):
            cost = usd(*tokens)
            if cost:
                self.times.append(when(time))
                self.sums.append(tuple(a + b for a, b in zip(self.sums[-1], cost)))

    def between(self, start, end):
        a, b = bisect.bisect_right(self.times, start), bisect.bisect_right(self.times, end)
        return tuple(y - x for x, y in zip(self.sums[a], self.sums[b]))


def readings(db, target, since=None):
    """{(resets_at, figure): [first time, last time]}: the first time a figure was read bounds the window's spend from
    below, the last from above. A session idle for a while shows an old figure again; only the times before a higher
    figure was first read count, so such a stale reading bounds nothing, even the first time it shows."""
    rows = db.execute(f'SELECT time, {target}, {target}_resets_at FROM usage_samples WHERE {target} IS NOT NULL AND '
                      f'{target}_resets_at IS NOT NULL AND time >= ? ORDER BY time', (since or '',)).fetchall()
    first = {}
    for time, value, resets in rows:
        first.setdefault((resets, value), time)
    higher = {key: min((t for (r, v), t in first.items() if r == key[0] and v > key[1]), default=None)
              for key in first}
    seen = {key: [time, time] for key, time in first.items() if higher[key] is None or time < higher[key]}
    for time, value, resets in rows:
        key = (resets, value)
        if key in seen and (higher[key] is None or time < higher[key]):
            seen[key][1] = max(seen[key][1], time)
    return seen


def predict(weights, spend):
    return sum(w * x for w, x in zip(weights, spend))


def miss(weights, spend, reading):
    """How far the prediction falls outside the reading's step `[r, r + 1]`, signed: below is negative."""
    p = predict(weights, spend)
    return p - reading if p < reading else p - reading - 1 if p > reading + 1 else 0.0


def fit(points, start=(0.65, 0.65, 0.65), steps=3000):
    """The weights, zero or more, that put the most spend inside its reading's step: accelerated projected gradient
    on the squared misses. `points`: [(spend by kind, reading)]."""
    if not points:
        return None
    scale = 2 * sum(sum(x * x for x in spend) for spend, _ in points) or 1.0
    w = list(start)
    y, t = list(w), 1.0
    for _ in range(steps):
        before = w
        grad = [0.0] * len(w)
        for spend, reading in points:
            m = miss(y, spend, reading)
            if m:
                for k, x in enumerate(spend):
                    grad[k] += 2 * m * x
        nxt = [max(0.0, a - g / scale) for a, g in zip(y, grad)]
        t_next = (1 + (1 + 4 * t * t) ** 0.5) / 2
        y = [a + (t - 1) / t_next * (a - b) for a, b in zip(nxt, w)]
        w, t = nxt, t_next
        if max(abs(a - b) for a, b in zip(w, before)) < 1e-7:
            break
    return w


def uncopied(db):
    """[(start, end)]: the spans where a session ran whose transcript is not copied yet, from its first reading when
    none of its replies is, else from its last copied reply when it has readings later than that by over COPY_LAG."""
    rows = db.execute("SELECT u.session_id, MIN(u.time), MAX(u.time), (SELECT MAX(time) FROM messages m WHERE "
                      "m.session_id = u.session_id AND m.role = 'assistant') FROM usage_samples u "
                      "GROUP BY u.session_id").fetchall()
    return [(when(copied or first), when(last)) for _, first, last, copied in rows
            if not copied or when(last) - when(copied) > COPY_LAG]


def fit_target(db, spend, target, gaps=(), now=None):
    """The fit of one window, or None when no reading of it has a reset time; a reading whose window overlaps one of
    the `gaps` (see `uncopied`) is left out."""
    span = db.execute(f'SELECT MIN(time), MAX(time) FROM usage_samples WHERE {target} IS NOT NULL AND '
                      f'{target}_resets_at IS NOT NULL').fetchone()
    if not span[1]:
        return None
    first, latest = span
    since = ts(when(latest) - timedelta(days=FIT_DAYS))
    points, missing = [], 0
    for (resets, value), times in readings(db, target, since).items():
        opened = datetime.fromtimestamp(resets, timezone.utc) - WINDOWS[target]
        for time in sorted(set(times)):
            moment = when(time)
            if any(start <= moment and end >= opened for start, end in gaps):
                missing += 1
                continue
            points.append((spend.between(opened, moment), value))
    if not points:
        return None
    weights = fit(points)
    kept = [p for p in points if miss(weights, *p) > -OTHER_SPEND[target]]
    if kept and len(kept) < len(points):
        weights = fit(kept, start=weights)
    # Every reading since the first counts towards learning, though the fit reads only the last FIT_DAYS.
    days = (when(latest) - when(first)).total_seconds() / 86400
    inside = sum(1 for p in kept if not miss(weights, *p)) / len(kept) if kept else 0.0
    return {'target': target, 'fitted_at': now or latest, 'since': since if since > first else first,
            'days': round(days, 2), 'readings': len(points), 'dropped': len(points) - len(kept), 'uncopied': missing,
            'w_output': weights[0], 'w_cache_read': weights[1], 'w_write': weights[2], 'inside': inside,
            'learning': int(days < LEARNING_DAYS or not kept)}


def create(db):
    for statement in SCHEMA.split(';'):  # not executescript, which would commit the build's transaction
        if statement.strip():
            db.execute(statement)


def build(db):
    """Fit both windows and write each session's usage in the tables `create` made; called by `claude-metrics build`."""
    spend = Spend(db)
    gaps = uncopied(db)
    fits = {}
    for target in WINDOWS:
        row = fit_target(db, spend, target, gaps)
        if row:
            fits[target] = (row['w_output'], row['w_cache_read'], row['w_write'])
            db.execute(f"INSERT INTO usage_fit ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                       list(row.values()))
    for (session_id,) in db.execute('SELECT session_id FROM sessions').fetchall():
        db.execute(f"INSERT INTO session_usage VALUES ({', '.join('?' for _ in range(12))})",
                   session_row(db, spend, session_id, fits))


def session_row(db, spend, session_id, fits):
    samples = db.execute('SELECT time, five_hour, five_hour_resets_at FROM usage_samples WHERE session_id = ? AND '
                         'five_hour IS NOT NULL ORDER BY time', (session_id,)).fetchall()
    first, last = (samples[0], samples[-1]) if samples else (None, None)
    measured = first and first[2] == last[2] and first[0] != last[0]
    own, own_span, replies, unpriced = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], 0, 0
    for time, *tokens in db.execute(f"SELECT time, {TOKENS} FROM messages WHERE session_id = ? AND "
                                    "role = 'assistant' AND inherited = 0", (session_id,)):
        replies += 1
        cost = usd(*tokens)
        if cost is None:
            unpriced += tokens[0] != '<synthetic>'
            continue
        own = [a + b for a, b in zip(own, cost)]
        if measured and time and first[0] < time <= last[0]:
            own_span = [a + b for a, b in zip(own_span, cost)]
    points = {t: round(predict(w, own), 2) for t, w in fits.items()}
    rise = share = None
    if measured:
        rise = last[1] - first[1]
        # The share in points, not USD: the fit weighs a USD of each kind differently.
        weights = fits.get('five_hour')
        everyone = weights and predict(weights, spend.between(when(first[0]), when(last[0])))
        share = round(predict(weights, own_span) / everyone, 3) if everyone else None
    return (session_id, replies, unpriced, *[round(x, 4) for x in own], points.get('five_hour'),
            points.get('seven_day'), first[0] if first else None, last[0] if last else None, rise, share)


def show(db, session=None):
    """Print the fit, or one session's usage (by name or id)."""
    fits = {row[0]: row for row in db.execute('SELECT target, days, readings, dropped, w_output, w_cache_read, '
                                              'w_write, inside, learning, uncopied FROM usage_fit')}
    if not session:
        if not fits:
            print('no plan usage readings yet: they come from the status cache (see the docs, "The status cache")')
            return 0
        for target, days, n, dropped, wo, wr, ww, inside, learning, missing in fits.values():
            state = ' (learning)' if learning else ''
            print(f'{target}{state}: points per USD of output {wo:.3f}, of cache reads {wr:.3f}, of input and cache '
                  f'writes {ww:.3f}; {n} readings of the last {FIT_DAYS} days ({days:.1f} days in all), '
                  f'{inside:.0%} inside their step, {dropped} left out as spent elsewhere'
                  + (f', {missing} more while a transcript was not copied yet' if missing else ''))
        return 0
    from .timeline import find
    session_id = find(db, session)
    row = session_id and db.execute('SELECT u.*, s.name FROM session_usage u JOIN sessions s USING (session_id) '
                                    'WHERE session_id = ?', (session_id,)).fetchone()
    if not row:
        print(f'claude-metrics: no session {session!r}')
        return 1
    (sid, replies, unpriced, uo, ur, uw, five, seven, first, last, rise, share, name) = row
    print(f'{name or sid}: {replies} replies, ${uo + ur + uw:.2f} API-equivalent (output ${uo:.2f}, cache reads '
          f'${ur:.2f}, input and cache writes ${uw:.2f})' + (f'; {unpriced} replies of unknown price' if unpriced
                                                               else ''))
    for target, label, value in (('five_hour', '5-hour', five), ('seven_day', '7-day', seven)):
        if value is not None:
            learning = ' (learning: {:.1f} days of readings)'.format(fits[target][1]) if fits[target][8] else ''
            print(f'  {label} window: about {value:.1f} points{learning}')
    if rise is not None:
        print(f'  measured: the 5-hour figure rose {rise:g} points between its first and last reading, all sessions '
              f'together; this one spent {share:.0%} of the priced tokens in that span' if share is not None else
              f'  measured: the 5-hour figure rose {rise:g} points between its first and last reading')
    return 0

