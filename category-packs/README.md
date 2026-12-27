# Category Packs

Keep the core skills general. Create a category pack only when a project has recurring category-specific tasks, domain rules or acceptance criteria that do not belong in the core.

## Active Packs

- `ai-code-review/` — **PR Sentinel** domain skills (10 skills): GitHub/GitLab/Bitbucket adapters, large-PR analysis, repository code intelligence, AI review engineering, hybrid security code review, false-positive evaluation, benchmark engineering, and model-provider integration. See `category-packs/ai-code-review/README.md` and `category-packs/ai-code-review/manifest.json`.

## Suggested Future Packs

- `saas/` — tenancy, roles, subscription lifecycle, usage limits, billing events, tenant isolation and data export.
- `ecommerce/` — product catalogue, inventory, checkout, payment provider integration, order lifecycle, refunds and tax review.
- `marketplace/` — buyer/seller roles, listings, trust and safety, dispute handling, payouts and marketplace liquidity.
- `ai-application/` — model selection, evaluation datasets, prompt/version management, privacy, fallback, latency and inference cost.
- `dashboard/` — data definitions, filters, permissions, exports, freshness and visualisation semantics.
- `business-website/` — sitemap, content governance, SEO, forms, CMS and conversion measurement.

Each pack should contain a `README.md`, one or more skills, references and templates as needed. State activation criteria and stage mapping. Reuse core skills instead of copying their instructions.
