"""labops — policy gate for a resident Windows operator.

This package is deliberately *not* an executor.  It classifies a proposed
command, asks a reviewer model for a second opinion, and records the
decision.  In Stage D the station host submits allowed requests through labd
with snapshots and audit.
"""

__version__ = "0.2.0"
