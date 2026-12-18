from django.db import models


class InvestigationOrchestrationPhase(models.TextChoices):
    INTAKE = "intake", "Intake"
    BROAD_SCAN = "broad_scan", "Broad scan"
    PLANNING = "planning", "Planning"
    INVESTIGATING = "investigating", "Investigating"
    JUDGING = "judging", "Judging"
    REPORTING = "reporting", "Reporting"
    METADATA = "metadata", "Metadata"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class InvestigationOrchestrationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PROCESSING = "processing", "Processing"
    AWAITING_INPUT = "awaiting_input", "Awaiting input"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class InvestigationOrchestrationCommandStatus(models.TextChoices):
    ACCEPTED = "accepted", "Accepted"
    DISPATCHED = "dispatched", "Dispatched"
    ACKNOWLEDGED = "acknowledged", "Acknowledged"
    FAILED = "failed", "Failed"


class InvestigationOrchestrationRerun(models.TextChoices):
    """What Seer did with a re-run it accepted."""

    STARTED = "started", "Started"
    HELD = "held", "Held until the busy run finishes"
    SKIPPED = "skipped", "Dropped before it started"
