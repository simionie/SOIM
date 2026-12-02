# MICHELE: nuovo file (tutto NUOVO): gestione comune degli errori delle chiamate SPICE
"""Uniform handling of errors raised by SPICE (spiceypy) calls.

Every SPICE failure is reported on the SOIM console (and therefore in the
terminal log) with the name of the SPICE function that failed and the reason
given by the toolkit, e.g.::

    [ERROR] SPICE sincpt failed (HRIC at 2027-03-13T00:00:00.000):
            SPICE(SPKINSUFFDATA) -- Insufficient ephemeris data ...

Two strategies are offered:

* ``spice_call`` for calls whose failure makes it impossible to go on (loading
  kernels, reading an instrument FoV, parsing timeline dates, ...): the error is
  reported and a ``SpiceCallError`` is raised.  ``SpiceCallError`` is a
  ``click.ClickException``, so the command line stops with a clean message
  instead of a Python traceback.
* ``report_spice_error`` for calls evaluated at every epoch of a timeline: the
  caller reports the error and continues with a fallback value (NaN, not
  found).  Identical errors (same function, same SPICE code) are printed only
  the first time, to avoid flooding the terminal; the existing counters of the
  simulation keep track of how many epochs were affected.
"""

import rich_click as click
from rich.markup import escape
from spiceypy.utils.exceptions import SpiceyError

from SOIM.lib.console import console

ERROR_TAG = "[red][ERROR][/red]"
WARNING_TAG = "[yellow][WARNING][/yellow]"

# Keys (function, SPICE short message) already printed by this process.
_reported = set()


def spice_reason(error):
    """Return the reason of a SPICE failure as ``SHORT -- long explanation``."""
    short = getattr(error, "short", "") or ""
    long = getattr(error, "long", "") or ""
    reason = " -- ".join(part.strip() for part in (short, long) if part.strip())
    if reason:
        return reason
    text = str(error).strip()
    return text or type(error).__name__


def spice_error_message(function, error, context=""):
    if callable(context):
        context = context()
    where = f" ({context})" if context else ""
    return f"SPICE {function} failed{where}: {spice_reason(error)}"


def report_spice_error(function, error, context="", *, once=True, warning=False):
    """Print a SPICE failure on the console.

    With ``once=True`` an error with the same function and SPICE code is
    printed only the first time it occurs in this process.  ``context`` may be
    a string or a callable returning one (evaluated only when printed).
    """
    if once:
        key = (function, getattr(error, "short", "") or type(error).__name__)
        if key in _reported:
            return
        _reported.add(key)
    tag = WARNING_TAG if warning else ERROR_TAG
    message = escape(spice_error_message(function, error, context))
    if once:
        message += " (further identical errors are not repeated)"
    console.print(f"{tag} {message}", soft_wrap=True)


class SpiceCallError(click.ClickException):
    """A SPICE call failed and the simulation cannot continue."""

    def __init__(self, function, error, context=""):
        self.function = function
        self.reason = spice_reason(error)
        super().__init__(spice_error_message(function, error, context))

    def __reduce__(self):
        # Keep the exception picklable across ProcessPoolExecutor workers.
        return (click.ClickException, (self.message,))


def spice_call(function, *args, context="", **kwargs):
    """Call the spiceypy ``function``; on failure report it and stop cleanly."""
    try:
        return function(*args, **kwargs)
    except Exception as error:  # SpiceyError, but also e.g. bad argument types
        name = getattr(function, "__name__", str(function))
        report_spice_error(name, error, context, once=False)
        raise SpiceCallError(name, error, context) from error


def epoch_context(instrument, et):
    """Lazy context ``<instrument> at <UTC>`` for per-epoch error messages."""
    return lambda: f"{instrument} at {safe_et2utc(et, 'ISOC', 3, report=False)}"


def safe_et2utc(et, fmt="ISOC", prec=3, context="", *, report=True):
    """Convert ET to UTC; if SPICE fails, report it and return ``ET <value>``."""
    import spiceypy

    try:
        return spiceypy.et2utc(et, fmt, prec)
    except SpiceyError as error:
        if report:
            report_spice_error("et2utc", error, context)
        return f"ET {et}"
