# HERO Team Architecture

## Concept

HERO is the accountable coordinator. Specialist skills are bounded roles. Shared project files are the source of truth. Stage gates prevent incomplete work from silently moving forward.

```mermaid
flowchart TD
  U[User / Product owner] --> H[HERO Orchestrator]
  H --> C[Classify request and SCALE stage]
  C --> T[Task graph + acceptance criteria]
  T --> R[Research Specialist]
  T --> P[Product Discovery]
  T --> UX[UI/UX Specialist]
  T --> ENG[Software Engineering]
  T --> QS[Quality + Security]
  T --> DEV[Automation + DevOps]
  T --> G[Launch + Growth]
  R --> H
  P --> H
  UX --> H
  ENG --> H
  QS --> H
  DEV --> H
  G --> H
  H --> K[Shared project knowledge]
  K --> V[Verified integrated deliverables]
  V --> U
```

## Core roles

| Skill | Owns | Does not own |
|---|---|---|
| HERO Orchestrator | Scope, task graph, routing, integration, gates, status | Pretending unavailable tools or independent agents exist |
| Research Specialist | Source discovery, comparison and evidence log | Making product decisions without context |
| Product Discovery | Problem framing, user needs, PRD and acceptance criteria | Choosing implementation details without engineering input |
| UI/UX Specialist | Journeys, information architecture, interaction and design system | Declaring backend behavior implemented |
| Software Engineering | Frontend/backend/API/database code and engineering notes | Self-approving high-risk security or production changes |
| Quality + Security | Test strategy, review, defect evidence, threat/privacy/accessibility checks | Claiming full compliance from a limited review |
| Automation + DevOps | CI/CD, operational workflows, observability and recovery | Deploying production or incurring costs without approval |
| Launch + Growth | Release planning, onboarding, distribution, metrics and business hypotheses | Guaranteeing revenue or manipulating users |

## Delegation rules

1. A task has one accountable owner.
2. The owner identifies dependencies and files/interfaces touched before editing.
3. Independent research, UX exploration and isolated test planning may run in parallel.
4. Shared-file edits, schema changes and API contract changes require coordination.
5. The specialist returns the completed artifact, verification evidence, open questions and handoff target.
6. HERO reviews acceptance criteria and integrates results.
7. If two specialists disagree, HERO records the alternatives, trade-offs and decision owner in `DECISIONS.md`.

## Handoff status lifecycle

`TODO → IN PROGRESS → UNDER REVIEW → APPROVED → DONE`

Use `BLOCKED` if a dependency, missing permission, missing input or tool limitation prevents progress. A blocked task must name its blocker and the action needed to unblock it.

## Execution modes

- **Native multi-agent:** use actual platform-supported sub-agents and preserve task IDs/handoffs.
- **Tools-assisted single agent:** use tools directly, keeping role boundaries and explicit review passes.
- **Chat-only:** simulate specialist perspectives sequentially. Label this as simulated work; never imply separate agents executed tasks.

## Source of truth

- Current status: `PROJECT_STATE.md`
- Tasks and ownership: `TASK_BOARD.md`
- Durable decisions: `DECISIONS.md`
- Research evidence: `RESEARCH_LOG.md`
- Stage process: `SCALE-PLAYBOOK.md`
