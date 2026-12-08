"""Compatibility shim — canonical implementation lives in ``rta.engine.diff.waivers``."""

import sys

from rta.engine.diff import waivers as _impl

sys.modules[__name__] = _impl
