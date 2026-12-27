# Research and Standards Baseline

**Baseline checked:** 25 December 2026. This is a curated starting set, not a claim that every research paper or web resource on software delivery has been reviewed. Re-check versions and publication dates when starting a real project.

## Agent skills and orchestration

- [Agent Skills open specification and repository](https://github.com/agentskills/agentskills) — common skill-folder approach and progressive disclosure.
- [OpenAI: Build skills](https://learn.chatgpt.com/docs/build-skills) — skill authoring for ChatGPT and Codex; skill folders include `SKILL.md` plus optional scripts, references and assets.
- [Claude Code: Skills](https://code.claude.com/docs/en/skills) — Claude Code's implementation of the Agent Skills format and its platform-specific extensions.

**Design implication:** keep this kit's skill frontmatter to the common `name` and `description` fields. Treat platform-specific metadata and sub-agent configuration as optional adapters, not required for the core skill to make sense.

## Security and secure development

- [OWASP Application Security Verification Standard](https://asvs.owasp.org/) — stable release listed as ASVS 5.0.0; use requirements proportionate to the application's risk and verify the current release before a formal assessment.
- [NIST Secure Software Development Framework, SP 800-218](https://csrc.nist.gov/pubs/sp/800/218/final) — secure software development practices for the SDLC.
- [OWASP Top 10](https://owasp.org/www-project-top-ten/) — awareness baseline; do not mistake the Top 10 for a complete security test plan.

## Accessibility and performance

- [W3C WCAG 2.2](https://www.w3.org/TR/WCAG22/) — web accessibility success criteria; conformance requires appropriate evaluation, not a visual impression alone.
- [Google web.dev Core Web Vitals](https://web.dev/articles/vitals) — user-centric field metrics: LCP, INP and CLS. Check current definitions and thresholds during the project.

## CI/CD and operations

- [GitHub Actions documentation](https://docs.github.com/en/actions) — examples of repeatable build, test and deployment workflows. Select equivalent CI/CD tooling when the repository uses another platform.
- Use an explicit launch checklist, service ownership, observability, backup/restore testing and a rollback plan appropriate to the product's criticality.

## Research protocol for every project

For every material decision, record:

1. Question being investigated.
2. Search date and project context.
3. Sources (prefer official documentation, standards, peer-reviewed work and maintainers).
4. Publication/update date when available.
5. Findings and limitations.
6. Conflicting evidence or trade-offs.
7. Decision and why it fits this project.
8. Revalidation trigger (version change, vendor change, new regulation, incident or periodic review).

Do not cite search-result snippets as if they were full-paper reviews. Open primary sources. Read the relevant sections. For academic research, distinguish peer-reviewed papers from preprints, vendor white papers and opinion pieces.
