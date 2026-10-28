"""The apply step of each config key that changes something outside its file: one table, so a key is never applied two
ways. `ws config` runs a key's step when it sets or unsets the key; `ws bootstrap` sets telemetry up through it.

A step takes the new value (None when the key is unset), does what the value asks, and returns the lines that say
what it changed; it raises ApplyError, having changed nothing, when it cannot, and ws config then puts the key back
as it was.
"""
from __future__ import annotations

import logging
from typing import Callable

from .config import ConfigError, canonical, to_bool
from .context import Context

log = logging.getLogger('ws.apply')


class ApplyError(Exception):
    """The step could not run: nothing changed, and the key is put back as it was."""


def telemetry(context: Context, value: str | None) -> list[str]:
    """metrics.telemetry in the global config: true adds the OpenTelemetry variables to the user's Claude Code
    settings and starts the receiver; false takes out those still holding ws's values and stops the receiver, its
    data kept; unset leaves both, for ws bootstrap to set up again."""
    from .claude import settings
    if value is None:
        return ['  note    metrics.telemetry unset: the next ws bootstrap with a workspace sets telemetry up']
    try:
        on = to_bool(value)
    except ValueError:
        raise ApplyError(f'metrics.telemetry takes true or false, not {value!r}') from None
    shown = context.shown(settings.user_settings(context))
    unit = settings.UNIT
    if on:
        if settings.claude_turns_off(context):
            # its opt-out wins; a key left true would tell ws bootstrap it was set up once the opt-out goes
            raise ApplyError(f'CLAUDE_CODE_ENABLE_TELEMETRY is off in {shown}, which wins: nothing set up, '
                             'metrics.telemetry left as it was; take it out first')
        try:
            added = settings.add_telemetry(context)
        except settings.SettingsError:
            raise ApplyError(f'{shown} is not a JSON object with an env object: nothing set up, '
                             'metrics.telemetry left as it was; fix it, then set it again') from None
        if added:
            log.warning('\n'.join([f"added to {shown}, Claude Code's settings for every session of yours:",
                                   *(f'  env.  {key}={value}' for key, value in added.items()),
                                   "so that claude-metrics records each API request's tokens and cost; its receiver "
                                   "keeps only the ws sessions'.",
                                   'To turn it off: ws config --global metrics.telemetry false']))
        if settings.start_receiver(context):
            return [f'  add     the user service {unit}, running']
        return ["  note    the receiver's user service could not be started; by hand:",
                f'            systemctl --user link {context.shown(settings.unit_file(context))}',
                f'            systemctl --user enable --now {unit}']
    try:
        removed = settings.remove_telemetry(context)
    except settings.SettingsError:
        raise ApplyError(f'{shown} is not a JSON object with an env object: nothing taken out, '
                         'metrics.telemetry left as it was; fix it, then set it again') from None
    lines = [f"  remove  {shown}: {', '.join(removed)}" if removed else f"  ok      {shown}: no variable of ws's"]
    if not settings.systemctl_found(context):
        lines += ['  note    systemctl not found, so the receiver is left as it is; by hand:',
                  f'            systemctl --user disable --now {unit}']
    elif not settings.receiver_set_up(context):
        lines.append(f'  ok      the user service {unit}: not set up')
    elif settings.stop_receiver(context):
        lines.append(f'  remove  the user service {unit}: disabled and stopped, its data kept')
    else:
        lines += [f"  note    the user service {unit} could not be stopped; by hand:",
                  f'            systemctl --user disable --now {unit}']
    return lines


STEPS: dict[tuple[str, str], Callable[[Context, str | None], list[str]]] = {
    ('global', 'metrics.telemetry'): telemetry,
}


def step(scope: str, name: str) -> Callable[[Context, str | None], list[str]] | None:
    """The apply step of a key in a scope ('global' or 'local'), or None when it has none."""
    try:
        return STEPS.get((scope, canonical(name)))
    except ConfigError:  # a name ws config refuses on its own
        return None
