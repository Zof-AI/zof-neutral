"""Backward-compatibility shim for the env-var prefix renames -> ``ZOF_NEUTRAL_*``.

The project's env-var prefix has changed twice as the name evolved:
``ZOF_NEUTRAL_AGENTS_`` (original) -> ``ZOF_NEUTRAL_`` -> ``ZOF_NEUTRAL_`` (current). All
current code reads the new ``ZOF_NEUTRAL_`` names. To keep existing deployments,
CI configs, and shell profiles that still export either older prefix working,
this shim mirrors every legacy variable onto its ``ZOF_NEUTRAL_`` equivalent at
process startup -- but only when the new name is unset, so an explicitly-set
``ZOF_NEUTRAL_`` value always wins.

The mirror is installed once, as early as possible, from
``zof_neutral/__init__.py`` so it runs before any submodule reads the
environment. Out-of-package entry points that read env *before* importing the
``zof-neutral`` package (the Docker / Databricks deploy entrypoints) call
:func:`mirror_legacy_env` directly.
"""

from __future__ import annotations

import os

# The current prefix, and every legacy prefix that maps onto it. Ordered
# newest-first so that when more than one legacy prefix is set for the same
# variable, the newer one wins (``setdefault`` keeps the first mirrored value).
# A variable named ``ZOF_NEUTRAL_FOO`` or ``ZOF_NEUTRAL_AGENTS_FOO`` is mirrored to
# ``ZOF_NEUTRAL_FOO``.
_NEW_PREFIX = "ZOF_NEUTRAL_"
_LEGACY_PREFIXES = ("ZOF_NEUTRAL_", "ZOF_NEUTRAL_AGENTS_")

# Module-level guard so repeated imports/calls don't rescan the environment.
_mirrored = False


def mirror_legacy_env() -> None:
    """
    Mirror legacy ``ZOF_NEUTRAL_*`` / ``ZOF_NEUTRAL_AGENTS_*`` env vars onto ``ZOF_NEUTRAL_*``.

    For every environment variable whose name starts with one of the legacy
    prefixes in :data:`_LEGACY_PREFIXES`, set the corresponding ``ZOF_NEUTRAL_``
    variable if (and only if) it is not already present -- so an explicitly-set
    new-name variable always takes precedence over a legacy one, and a newer
    legacy prefix takes precedence over an older one. Idempotent and cheap:
    calls after the first are no-ops.

    Example: with ``ZOF_NEUTRAL_AGENTS_SKIP_WEB_UI=1`` in the environment and no
    ``ZOF_NEUTRAL_SKIP_WEB_UI`` set, this leaves ``ZOF_NEUTRAL_SKIP_WEB_UI=1``.

    :returns: ``None``. Mutates :data:`os.environ` in place.
    """
    global _mirrored
    if _mirrored:
        return
    for legacy_prefix in _LEGACY_PREFIXES:
        for name, value in list(os.environ.items()):
            if name.startswith(legacy_prefix):
                new_name = _NEW_PREFIX + name[len(legacy_prefix) :]
                os.environ.setdefault(new_name, value)
    _mirrored = True
