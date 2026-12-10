"""Compatibility shim — canonical implementation lives in ``rta.engine.budget.io_budget``."""

import sys

from rta.engine.budget import io_budget as _impl

sys.modules[__name__] = _impl
