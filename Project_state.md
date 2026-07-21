# Project State: Maui Photographer Agent

> **Last updated:** 2026-07-20
> **Current phase:** build (complete — ready for use)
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
- [x] Project directory structure + git repo
- [x] Core types + config (Phase 0)
- [x] Inventory + order workflow (Phase 1)
- [x] Website manager + curation engine (Phase 2)
- [x] Social adapters + social media manager (Phase 3)
- [x] Attribution + viral scheduler (Phase 4)
- [x] Owner dashboard (Phase 5)
- [x] Orchestrator + CLI (Phase 6)
- [x] 249 tests passing
- [x] README.md
- [x] Pushed to GitHub

### In Progress
- (nothing)

### Not Started
- [ ] Real API integration (Instagram Graph API, Facebook, Pinterest, Twitter)
- [ ] Website platform integration (Shopify/Squarespace/Wix)
- [ ] Print partner API integration (Bay Photo, WHCC)

## 3. Architecture & Key Decisions

| Decision | Rationale | Date |
|---|---|---|
| SQLite for all persistence | Lightweight, file-based, no server needed | 2026-07-20 |
| Mock mode for all external APIs | Testable without credentials; safe on Jetson | 2026-07-20 |
| Flask for dashboard | Lightweight, no build step, vanilla JS | 2026-07-20 |
| Adapter pattern for social platforms | Easy to add new platforms | 2026-07-20 |
| EMA-based learning for viral scheduler | No external ML deps; works on ARM64 | 2026-07-20 |
| 3 attribution models | last_touch, first_touch, multi_touch for flexibility | 2026-07-20 |

## 4. Blockers & Risks
- **Future:** Social platform API integration requires OAuth credentials
- **Future:** Website platform depends on which service photographer uses

## 5. Next Step (only ONE)
> **Next:** Add real Instagram Graph API integration (when credentials available)

## 6. Environment & Tooling Notes
- Runtime: Python 3.10+ on Jetson (ARM64)
- Key deps: PyYAML, Flask, requests, pytest
- Dashboard port: 9194
- Mock mode: true (set to false when credentials are configured)

## 7. Recent Session Log
- 2026-07-20: Full project built — 13 modules, 249 tests, README, pushed to GitHub

## 8. References
- Build prompts: `PROMPTS.md`
- GitHub: https://github.com/drwjkirkpatrick-web/maui-photographer-agent