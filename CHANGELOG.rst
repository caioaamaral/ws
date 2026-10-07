=========
Changelog
=========

All notable changes to this project are documented here.

The format follows `Keep a Changelog <https://keepachangelog.com/en/1.1.0/>`_
and the project adheres to `Semantic Versioning <https://semver.org/spec/v2.0.0.html>`_.

Unreleased
==========

Added
-----

- The ``ws`` command and its commands (``lib/ws/``), with the bash completion; the tool's files (``WS_TOOL``) are
  found apart from the workspaces (``WS_HOME``, default ``~/ws``), so ``~/ws`` can link to the package.
- Scripts: markdown and mermaid linters, mermaid renderer, amend helper, network probe, session evaluation harness.
- ``ws ci``: the checks of a workspace and of this package.
- The workspace template used by ``ws new``.
- The Claude Code marketplace ``ws``: plugins ``ws`` (skills and hooks) and ``linter``.
- Documentation: architecture, Claude Code setup, workspace content formats, ADR-0001.
