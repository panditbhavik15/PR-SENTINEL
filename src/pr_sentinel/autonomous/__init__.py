"""Phase 5: Autonomous Repository Intelligence & Multi-Agent System."""

from pr_sentinel.autonomous.agents import CoordinatorAgent, ModelRouter
from pr_sentinel.autonomous.indexer import RepositoryIntelligenceEngine
from pr_sentinel.autonomous.models import (
    AgentEventLog,
    AgentRole,
    AgentTaskRecord,
    AutonomousMetrics,
    AutonomousWorkflowResult,
    ChangeImpactReport,
    PrioritizedFinding,
    Recommendation,
    RegressionReport,
    RepoEvent,
    RepoEventType,
    RepoIndexSnapshot,
    SearchHit,
)
from pr_sentinel.autonomous.monitor import RepositoryMonitor, ScheduledMonitorLoop
from pr_sentinel.autonomous.prioritization import PrioritizationEngine
from pr_sentinel.autonomous.recommendations import RecommendationEngine
from pr_sentinel.autonomous.regression import RegressionDetector

__all__ = [
    "AgentEventLog",
    "AgentRole",
    "AgentTaskRecord",
    "AutonomousMetrics",
    "AutonomousWorkflowResult",
    "ChangeImpactReport",
    "CoordinatorAgent",
    "ModelRouter",
    "PrioritizationEngine",
    "PrioritizedFinding",
    "Recommendation",
    "RecommendationEngine",
    "RegressionDetector",
    "RegressionReport",
    "RepoEvent",
    "RepoEventType",
    "RepoIndexSnapshot",
    "RepositoryIntelligenceEngine",
    "RepositoryMonitor",
    "ScheduledMonitorLoop",
    "SearchHit",
]
