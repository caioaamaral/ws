"""A workspace's Claude Code sessions: entrypoints, forks, their bounds, briefs, requests and handoffs (`ws claude`).

Each module returns data and raises ClaudeError (ws.claude.place) for a refusal; only ws.claude.cli prints. The hooks
run `ws claude` on every prompt, so the cli imports only the modules of the command it runs.
"""
