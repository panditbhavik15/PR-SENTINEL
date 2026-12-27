# SCALE Playbook

## Purpose

SCALE is a repeatable lifecycle for delivering web products. The lifecycle is stable; the selected tasks, specialists, tools and depth vary by product category, risk and complexity.

## Lifecycle overview

```mermaid
flowchart TD
  I[Idea / request] --> H[HERO: clarify outcome and classify]
  H --> R[Select skills and build task graph]
  R --> S[S — Setup]
  S --> SG{Setup gate passed?}
  SG -- No --> SF[Resolve gaps / revise scope] --> S
  SG -- Yes --> C[C — Creation]
  C --> CG{MVP and acceptance tests pass?}
  CG -- No --> CF[Fix / retest] --> C
  CG -- Yes --> A[A — Automation]
  A --> AG{Critical workflows repeatable?}
  AG -- No --> AF[Repair / verify] --> A
  AG -- Yes --> L[L — Launch]
  L --> LG{Release approved?}
  LG -- No --> LF[Resolve blocker / rollback] --> L
  LG -- Yes --> E[E — Earning / measurable value]
  E --> M[Measure outcomes and feedback]
  M --> H
```

## Stage S — Setup

**Objective:** reduce uncertainty enough to make a responsible implementation plan.

### Workstreams
- Discovery: problem, audience, current workaround, user needs and context.
- Research: competitors, market signals, technical options, regulations and standards relevant to the product.
- Product definition: goals, non-goals, personas or user roles, journeys, functional requirements and constraints.
- Architecture: system context, major components, data flows, trust boundaries, integrations and deployment shape.
- Planning: milestone roadmap, dependencies, risks, effort ranges and acceptance criteria.
- Environment: repository, branching conventions, secrets handling, development setup and team documentation.

### Deliverables
- Project brief and assumption log.
- Research log with dated sources.
- PRD (or proportionate product brief).
- SRS / interface specification when the scope justifies it.
- Prioritized feature list (MVP / later / out of scope).
- Architecture overview and key decision records.
- Initial data model/API contracts where needed.
- Risk register and roadmap.
- Development environment instructions.

### Exit gate
PASS only when the problem, intended users, MVP scope, key risks, technical approach and acceptance criteria are sufficiently clear. A small static website may need a compact brief rather than heavyweight PRD/SRS documents.

## Stage C — Creation

**Objective:** produce a working, reviewable product in small increments.

### Workstreams
- Experience: user journeys, responsive layouts, states, content and design system.
- Engineering: vertical slices that connect UI, API and data as needed.
- Integration: third-party APIs, authentication, payments, AI services or messaging—only when required.
- Quality: unit, integration, end-to-end, accessibility and exploratory tests proportionate to risk.
- Documentation: setup, architecture, API contracts and operational assumptions.

### Deliverables
- Wireframes/prototype or documented interaction decisions.
- Working MVP in the target environment.
- Source code and configuration without committed secrets.
- Database migrations/schema and API contracts when applicable.
- Test results and known limitations.
- Developer setup and user-facing documentation as required.

### Exit gate
PASS when the MVP's critical user journeys work, acceptance criteria are evidenced, high-severity defects are addressed, and the product can be run or demonstrated reliably.

## Stage A — Automation

**Objective:** make quality and operations repeatable rather than manual and fragile.

### Workstreams
- CI checks: lint, formatting, type-check, tests, dependency checks and builds.
- CD: staging and production deployment pipelines with access control and approvals.
- Operations: logs, metrics, tracing where appropriate, alerts, backups and restore tests.
- Integrations: event handling, retries, idempotency, rate limits and failure handling.
- Human control: approval gates for money movement, destructive actions, user communications or production changes.

### Deliverables
- CI workflow and test automation.
- Deployment pipeline where supported.
- Integration and scheduled-job documentation.
- Observability and alert plan.
- Backup and recovery runbook where data warrants it.
- Manual fallback procedure.

### Exit gate
PASS when critical workflows can be repeated, failures are surfaced, credentials are managed safely, and recovery/fallback is understood. Automation should not create uncontrolled irreversible side effects.

## Stage L — Launch

**Objective:** release safely and make the product observable.

### Workstreams
- Environment and configuration: domain, hosting, TLS, secrets and environment separation.
- Security and privacy: threat review, access control, dependency review, data minimization and relevant compliance checks.
- Quality: responsive/device/browser checks, WCAG review, performance and smoke tests.
- Release: versioning, migration plan, release notes, rollback and owner assignment.
- Operations: analytics, monitoring, error reporting, support path and user onboarding.

### Deliverables
- Release candidate and deployment record.
- Launch-readiness checklist with evidence.
- Security/privacy review and unresolved risks.
- Accessibility and performance results.
- Rollback and incident contacts/process.
- Analytics and support setup.

### Exit gate
PASS only when the authorised release owner approves, critical tests pass, critical security/privacy blockers are handled, monitoring exists and rollback is viable. A production deployment must never be claimed unless actually performed and verified.

## Stage E — Earning / Measurable Value

**Objective:** test whether the product creates sustainable value.

### Workstreams
- Value: define the outcome the product creates and how it is measured.
- Business model: subscriptions, one-time purchase, transaction fees, services, sponsorship, internal cost savings, adoption or mission outcomes as appropriate.
- Distribution: channels, positioning, onboarding and partnerships.
- Economics: costs, pricing hypotheses, conversion, retention, support burden and margins where applicable.
- Learning: user feedback, experiments, prioritised improvements and roadmap refresh.

### Deliverables
- Value proposition and monetization hypothesis.
- Pricing and packaging proposal where relevant.
- Acquisition/distribution plan.
- Metrics dashboard specification.
- Experiment backlog and retention plan.
- Updated roadmap based on evidence.

### Exit gate
Do not use revenue as a mandatory pass condition for a new product. Pass when the value model and measurement plan are explicit and the team has an evidence-based learning loop. Report actual sales/adoption separately from forecasts or hypotheses.

## Complexity levels

| Level | Typical scope | Documentation depth | Validation depth |
|---|---|---|---|
| Small | Landing page, portfolio, basic informational site | Brief, sitemap, design notes, launch checklist | Responsive checks, links, forms, basic accessibility/performance |
| Medium | Dashboard, CRUD app, booking site, small SaaS MVP | PRD, component/data model, API notes, test plan | Unit/integration/E2E for key paths, security basics, backup plan |
| High | Marketplace, multi-tenant SaaS, AI product, payments or sensitive data | Full requirements, architecture/ADRs, threat model, runbooks | Strong test coverage, security review, privacy assessment, observability, recovery and release controls |

Complexity is based on data sensitivity, roles/permissions, integration count, business criticality, concurrency, compliance exposure, reversibility and failure impact—not just number of screens.

## Project tailoring rule

Do not force all outputs on all projects. Select a proportionate artifact set. Record why an artifact is omitted when it would otherwise be expected for a high-risk project.
