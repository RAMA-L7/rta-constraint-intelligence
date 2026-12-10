"""Compatibility shim — canonical implementation lives in ``rta.engine.budget.sta_feedback``."""

import sys

from rta.engine.budget import sta_feedback as _impl

sys.modules[__name__] = _impl
