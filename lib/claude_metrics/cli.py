"""claude-metrics: the record of the Claude Code sessions, and the tables and datasets built from it.

Commands:
  hook                    the hook command: records the event with its time, and the status line's latest input
                          when it changed (copies the transcript at SessionEnd and PreCompact)
  otel [--port N]         the OpenTelemetry receiver (OTLP over HTTP, JSON), on 127.0.0.1:4318 by default
  copy [--transcripts | --session ID] [--docs]
                          copy the transcripts that grew (or only that session's) and the *.trailer.md files that
                          changed (both by default)
  build                   build derived/metrics.sqlite and every session's timeline from raw/
  timeline <session> [--text] [--all]
                          print one session's timeline; --text joins the prompts' and replies' text from raw/, --all
                          includes what a fork inherited from its entrypoint
  usage [<session>]       the plan's usage: the fit of points per USD by kind of token, or what one session spent
                          of the 5-hour and 7-day windows (an estimate from its tokens)
  export <dataset> [--out FILE]
                          write a dataset as CSV into derived/exports/ (handoff_outcomes, context_curves, plan_usage)
"""
import os
import sys
from pathlib import Path




def value(args, flag):
    """The value after `flag`, or None; exits when the flag is there without one."""
    if flag not in args:
        return None
    at = args.index(flag)
    if at + 1 >= len(args) or not args[at + 1] or args[at + 1].startswith('--'):
        sys.exit(f'claude-metrics: {flag} needs a value')
    return args[at + 1]


def positional(args, flags_with_value=()):
    """The first argument that is neither a flag nor a flag's value."""
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in flags_with_value:
            skip = True
        elif not arg.startswith('--'):
            return arg
    return None


def main(argv):
    if not argv or argv[0] in ('-h', '--help', 'help'):
        print(__doc__.strip())
        return 0
    command, args = argv[0], argv[1:]
    # Each command imports only its modules: the hook runs at every prompt and turn end, and waits for none of them.
    if command == 'hook':
        from claude_metrics import record
        return record.hook()
    from claude_metrics import common
    db = common.instance_metrics() / 'derived' / 'metrics.sqlite'
    if command == 'otel':
        from claude_metrics import otel
        otel.serve(int(value(args, '--port') or 4318))
        return 0
    if command == 'copy':
        from claude_metrics import copy
        session = value(args, '--session')
        both = not {'--transcripts', '--session', '--docs'} & set(args)
        if both or '--transcripts' in args or session:
            print(f'transcripts: {copy.copy_transcripts(session=session)} files copied')
        if both or '--docs' in args:
            print(f'docs: {copy.copy_docs()} files copied')
        return 0
    if command == 'build':
        from claude_metrics import build, timeline
        out, counts = build.build()
        print(f'{out}: ' + ', '.join(f'{k} {v}' for k, v in counts.items() if k != 'build_info'))
        print(f'timelines: {timeline.write_all(out)} sessions')
        return 0
    if command in ('timeline', 'export'):
        if not positional(args, ('--out',)):
            sys.exit(f'claude-metrics: {command} needs a ' + ('session' if command == 'timeline' else 'dataset'))
        if not db.is_file():
            sys.exit(f'claude-metrics: no {db} yet; run claude-metrics build')
    if command == 'timeline':
        from claude_metrics import timeline
        return timeline.show(db, positional(args), with_text='--text' in args, own_only='--all' not in args)
    if command == 'usage':
        if not db.is_file():
            sys.exit(f'claude-metrics: no {db} yet; run claude-metrics build')
        import sqlite3
        from claude_metrics import usage
        return usage.show(sqlite3.connect(db), positional(args))
    if command == 'export':
        from claude_metrics import datasets
        out, rows = datasets.export(positional(args, ('--out',)), db, value(args, '--out'))
        print(f'{out}: {rows} rows')
        return 0
    print(f'claude-metrics: unknown command {command!r} (see claude-metrics --help)', file=sys.stderr)
    return 2


def run():
    """The console script `claude-metrics`, and bin/claude-metrics."""
    sys.exit(main(sys.argv[1:]))


if __name__ == '__main__':
    run()
