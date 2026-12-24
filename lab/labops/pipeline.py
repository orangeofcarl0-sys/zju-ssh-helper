"""Policy pipeline: classifier -> reviewer -> decision.

The gate itself never executes.  In Stage D the host's labops_exec/labops_submit
tools submit an allowed request to labd, where snapshots and audit live.
"""
from __future__ import annotations

from typing import Optional

from .guard import Decision, RANK, Request, classify
from .reviewer import OpenAIReviewer, Review

DEFAULT_MIN_CONFIDENCE = 0.8


class Gate:
    def __init__(
        self,
        reviewer: Optional[OpenAIReviewer] = None,
        min_confidence: float = DEFAULT_MIN_CONFIDENCE,
        shadow: bool = True,
    ):
        self.reviewer = reviewer or OpenAIReviewer()
        self.min_confidence = min_confidence
        self.shadow = shadow

    def evaluate(self, request: Request) -> Decision:
        base = classify(request)
        # T3 is a hard deny: the reviewer cannot override the deterministic list.
        if base.tier == "T3":
            return base
        # T0 is cheap, read-only and safe to auto-allow even without a reviewer.
        if base.tier == "T0":
            return base
        # T1 is workspace-scoped mutation: auto-allow and rely on the executor
        # snapshot/rollback for the workspace, keeping ordinary work frictionless.
        if base.tier == "T1":
            reasons = list(base.reasons) + ["工作区内变更自动放行（快照兜底）"]
            return Decision("T1", "allow", reasons, "classifier", 1.0, self.shadow)

        review: Review = self.reviewer.review(request, base)
        reasons = list(base.reasons) + [f"reviewer: {r}" for r in review.reasons]

        if review.tier == "T3":
            return Decision("T3", "deny", reasons, "reviewer", review.confidence, self.shadow)
        if review.decision == "deny":
            return Decision(review.tier, "deny", reasons, "reviewer", review.confidence, self.shadow)
        if review.confidence < self.min_confidence:
            reasons.append(
                f"confidence {review.confidence:.2f} < {self.min_confidence:.2f}"
            )
            return Decision(review.tier, "deny", reasons, "reviewer", review.confidence, self.shadow)
        if RANK[review.tier] != RANK[base.tier]:
            reasons.append(f"tier mismatch: classifier={base.tier} reviewer={review.tier}")
            return Decision(review.tier, "deny", reasons, "reviewer", review.confidence, self.shadow)
        if review.tier == "T4" or review.decision == "queue":
            return Decision(review.tier, "queue", reasons, "reviewer", review.confidence, self.shadow)
        return Decision(review.tier, "allow", reasons, "reviewer", review.confidence, self.shadow)
