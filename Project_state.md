# Project State: Maui Photographer Agent

> **Last updated:** 2026-07-20
> **Current phase:** build
> **Overall health:** green

---

## 1. Goal (1–2 sentences)
A companion agent for a self-employed Maui photographer that markets photographs
across social media, manages website listings, tracks live inventory, handles
custom orders, and learns which social content drives purchases — all visible
through an owner-facing dashboard.

## 2. Current Status

### Done
- [x] PROMPTS.md with 13 testable build prompts
- [x] Project directory structure created

### In Progress
- [ ] Core types + config (Phase 0)

### Not Started
- [ ] Inventory + orders (Phase 1)
- [ ] Website + curation (Phase 2)
- [ ] Social media (Phase 3)
- [ ] Attribution + viral scheduler (Phase 4)
- [ ] Dashboard (Phase 5)
- [ ] Orchestrator + CLI (Phase 6)
- [ ] Tests + README + push

## 3. Architecture & Key Decisions

| Decision | Rationale | Date |
|---|---|---|
| SQLite for all persistence | Lightweight, file-based, no server needed — matches Jetson constraints | 2026-07-20 |
| Mock mode for all external APIs | Testable without credentials; safe on Jetson | 2026-07-20 |
| Flask for dashboard | Lightweight, no build step, vanilla JS frontend | 2026-07-20 |
| Adapter pattern for social platforms | Easy to add new platforms without touching business logic | 2026-07-20 |
| EMA-based learning for viral scheduler | No external ML deps; works on ARM64 | 2026-07-20 |
| Module-per-file architecture | Matches Walker's convention from executive-assistant | 2026-07-20 |

## 4. Blockers & Risks
- **Risk:** Social platform APIs require credentials → mock_mode covers all
  testing; real keys added later via config
- **Risk:** Website API depends on platform (Shopify/Wix/Squarespace) → abstracted
  behind WebsiteManager with mock first

## 5. Next Step (only ONE)
> **Next:** Build core/types.py and core/config.py (Phase 0)

## 6. Environment & Tooling Notes
- Runtime: Python 3.10+ on Jetson (ARM64)
- Key deps: PyYAML, Flask, requests, pytest
- Hermes skills: software-development-workflows, project-state-management
- Deployment: local Flask dashboard + CLI

## 7. Recent Session Log
- 2026-07-20: Project created, PROMPTS.md written, build started

## 8. References
- Build prompts: `PROMPTS.md`