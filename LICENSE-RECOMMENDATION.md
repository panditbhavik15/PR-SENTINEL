# License Recommendation — PR Sentinel

> **Owner:** `launch-growth` & `hero-orchestrator` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-018` | **Last updated:** `2026-12-27`
>
> **IMPORTANT:** **No `LICENSE` file has been applied to the repository yet.** Do not add `LICENSE` until the project owner explicitly approves one option below (`DEC-014`). Note: This document is engineering/open-source analysis, **not legal advice**.

## 1. Options Evaluated (`RS-021`)

| License | Type | Explicit Patent Grant | SaaS / Network Copyleft | Corporate Adoption Friction | Risk of Closed-Source Hosted Fork | Key Consequence for PR Sentinel |
|---|---|---|---|---|---|---|
| **Apache-2.0** *(Recommended)* | Permissive | **Yes** (+ retaliation clause) | No | Very Low | Medium-High (someone could host a modified SaaS privately) | Protects contributors & users on patents, matches standard dev-tool expectations (`OSV-Scanner`, `Trivy`), maximizes enterprise/OSS adoption & contribution without CLA friction. |
| **MIT** | Permissive | No | No | Lowest | Medium-High | Simplest notice (`PR-Agent`, `Gitleaks`, `Tree-sitter`, `Ollama`), but lacks explicit patent grant & retaliation clause. |
| **AGPL-3.0** | Strong network copyleft | Yes | **Yes** (closes SaaS loophole) | **High** (many corporate legal teams ban AGPL internally or require careful review) | Low (modified network services must disclose source) | Used by `Kodus` (`RS-005`). Strong protection against cloud free-riding, *but* makes corporate adoption and plugin embedding harder unless paired with commercial dual-licensing. |

## 2. Recommendation: **Apache-2.0**
Why Apache-2.0 fits PR Sentinel's goals (`/coach` + `/lindy`):
1. **Adoption & trust:** Security-conscious engineering teams often reject AGPL tools during legal procurement, even for internal self-hosting. Apache-2.0 removes that barrier while providing **explicit patent protection** missing from MIT.
2. **Ecosystem compatibility:** Integrates cleanly with MIT (`Gitleaks`, `Tree-sitter`, `Ollama`), Apache-2.0 (`OSV-Scanner`, `Trivy`), and external LGPL-2.1 CLI invocation (`Opengrep` / `Semgrep CE` invoked as separate subprocesses, **not** statically linked or modified — confirm license compliance before shipping binaries in Docker images!).
3. **Rule-license trap avoided:** Do **not** bundle `semgrep-rules` (Semgrep Rules License v1.0 restricts third-party redistribution — `RS-012`). Verify `opengrep/opengrep-rules` SPDX license before bundling any rules; otherwise ship only PR Sentinel's own Apache-2.0 rules + support user-supplied rules.
4. **Future optionality:** Preserves the option to offer hosted/support services later without blocking open-source adoption today. (Note: if the owner strongly prioritizes preventing closed-source SaaS forks over maximum enterprise adoption, **AGPL-3.0** is the clear alternative.)

## 3. Dependency License Hygiene Checklist (Before v0.1 Release)
- [ ] Owner explicitly approves Apache-2.0, MIT, or AGPL-3.0.
- [ ] Add approved `LICENSE` + `NOTICE` (if Apache-2.0) + `THIRD_PARTY_NOTICES.md`.
- [ ] Verify SPDX license of every PyPI dep, Tree-sitter grammar wheel, and bundled binary/ruleset (`ASM-005`, `ASM-006`).
- [ ] Keep `Opengrep`/`Semgrep CE` invocation subprocess-isolated; record LGPL-2.1 notices if redistributed in a container image.
- [ ] Decide contribution agreement policy (start lightweight: **Developer Certificate of Origin / DCO** `Signed-off-by` instead of heavyweight CLA).
