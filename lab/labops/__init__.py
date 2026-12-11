"""labops — shadow-mode policy gate for a resident Windows operator.

This package is deliberately *not* an executor.  It classifies a proposed
command, asks a reviewer model for a second opinion, and records the
decision.  Execution is added only after the snapshot/rollback design is
settled.
"""

__version__ = "0.2.0"
