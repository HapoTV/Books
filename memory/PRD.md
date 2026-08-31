# Hapo Group Accounting Platform — PRD

## Original Problem Statement
Multi-entity, double-entry accounting web application for Hapo Group (holding company with 6 operating subsidiaries + the Group holding entity). Each subsidiary keeps independent books; the Group entity gets consolidated read access. Target feature parity with modern cloud accounting software. Staged build, tested each stage before the next.

## Architecture
- **Frontend**: React 19 + Tailwind, Chivo/IBM Plex Sans, Phosphor icons, Recharts. Swiss/high-contrast (Klein blue #002FA7). Per-entity brand accent via `--brand` CSS var.
- **Backend**: FastAPI, REST under `/api`. `server.py` (routes, ~2400 lines — monolithic, split later), `auth.py` (JWT), `seed_data.py`, `storage.py` (Emergent object storage).
- **Database**: MongoDB (motor).
- **Auth**: JWT email/password (bcrypt), token in localStorage `hapo_token` + cookies. RBAC per entity: owner/admin/accountant/bookkeeper/viewer.
- **Currency**: ZAR for all entities.
- **Scheduling**: Platform cron via `.emergent/crons.yml`; cron endpoints secured by `WEBHOOK_CRON_SECRET` (backend/.env).

## User Personas
- **Owner/Admin** (dumile@hapogroup.co.za): full access to all 7 entities.
- **Accountant/Bookkeeper**: post journals, manage COA on assigned entities.
- **Viewer**: read-only.

## Core Requirements (static)
1. Every transaction resolves to a balanced journal entry (debits == credits).
2. Standardized 34-account COA per subsidiary.
3. Row-level entity isolation; Group entity aggregates subsidiaries.
4. journal_entries is the single source of truth.

## Implemented
### Stages 1–4 ✅ (tested)
- JWT auth + 7 seeded entities + entity switcher.
- Chart of Accounts CRUD + CSV import; Manual Journal Entries (strict balance).
- Contacts; Sales Invoices (auto-post JE, tax-invoice PDF); Payments.
- Bills/Payables (auto-post JE); supplier payments.
- Reports: Trial Balance, P&L, Balance Sheet, Aged AR/AP, Cash Flow — all PDF/Excel.
- Group Consolidation (summary, P&L, BS, cash flow) for holding entity.
- Company branding: per-entity logo (object storage) + brand colour; branded PDFs.
- Banking: bank accounts CRUD, CSV import, match/categorise reconciliation.

### Stage 5 batch ✅ (tested 2026-06, iteration_6, 100%)
- **Supplier Bill PDF**: `GET /api/entities/{id}/bills/{id}/pdf` — branded, reuses invoice layout (`_invoice_pdf(..., kind="bill")`). PDF button on Bills rows.
- **Bank Feed Rules**: `bank_rules` collection; GET/POST/DELETE `/api/entities/{id}/bank-rules`. `_rule_suggestion` attaches `suggested_account_id` on bank txn list; Reconcile → Categorise pre-selects + shows "Rule suggests…" hint. "Feed Rules" modal on Banking page.
- **Recurring Invoices**: `recurring_invoices` collection; GET/POST/PUT/DELETE + `/run-now`; cron `POST /api/cron/recurring-invoices` (Bearer WEBHOOK_CRON_SECRET, backgrounds `_run_due_recurring`, monthly catch-up). Auto-generates & posts "sent" invoices. Page `/recurring-invoices` (Sales → Recurring).
- **VAT Summary**: `GET /api/entities/{id}/reports/vat-summary?month=YYYY-MM` (+ /export) — Output VAT (2100) vs Input VAT (1400), net, sales/purchases ex-VAT. Page `/vat-report` (Reports → VAT Summary), monthly picker.
- **Landing logo**: hapo logo (`frontend/public/hapo-logo.webp`) on Login page.

### `.emergent/crons.yml`
- `recurring-invoices`, `recurring-bills`, `asset-depreciation` — each daily `0 6 * * *`.

### Stage 6 batch ✅ (tested 2026-06, iteration_7, 100%)
- **Quotes**: `quotes` collection; CRUD + `/send` `/accept` `/decline` `/convert` `/pdf`. Lifecycle draft→sent→accepted/declined→invoiced. Convert creates a DRAFT invoice (no posting until approved). Branded PDF via `_invoice_pdf(kind="quote")`. Pages `/quotes`, `/quotes/new`, `/quotes/:id` (Sales→Quotes).
- **VAT201 Return**: `reports/vat-summary` rewritten to SARS boxes (1 standard-rated, 2 zero-rated, 4 output VAT, 14 purchases, 15 input VAT, 20 net). Document-based (invoices & bills in period). Page `/vat-report` (Reports→VAT Summary), monthly picker, PDF/Excel.
- **Fixed Assets**: `fixed_assets` collection; straight-line monthly depreciation (Dr 6700 / Cr 1590). CRUD + `/run-depreciation` + cron `/api/cron/asset-depreciation`. Auto-stops when fully depreciated. Page `/fixed-assets` (Assets→Fixed Assets).
- **Recurring Bills**: `recurring_bills` collection mirroring recurring invoices; auto-posts approved supplier bills monthly. CRUD + `/run-now` + cron `/api/cron/recurring-bills`. Page `/recurring-bills` (Purchases→Recurring Bills).
- **Historical Invoice Import**: `POST /entities/{id}/invoices/import` — CSV rows grouped by invoice_number (multi-line), auto-creates unknown customers, maps account_code (default 4000) + tax_percent; posts JE when status=sent. "Import" button on Invoices page.

## Prioritized Backlog (remaining)
- **P1**: Multi-currency invoicing (exchange_rates); Budget vs actual; Full audit-trail viewer.
- **P2**: 2FA; Intercompany elimination; basic inventory (COGS on sale); asset disposal/revaluation; reducing-balance depreciation option.

## Non-blocker tech debt (from code review, iteration_6)
- Blob download helpers (Bills.openPdf, VATReport.exportFile, Recurring runNow) use raw fetch without `response.ok` check — a 401/500 downloads an error page silently. Prefer axios `responseType:'blob'`.
- No dedup guard on bank_rules (entity_id, match_text, direction) — duplicates allowed; suggestion picks first match.
- Recurring toggle() resends full body to flip status — consider a dedicated pause/resume route.
- Per-row hover actions lack focus-visible variants (keyboard a11y).
- server.py monolithic (~2400 lines) — split into routers.

## Credentials
- dumile@hapogroup.co.za / Hapo@2026 (owner, all 7 entities). See test_credentials.md.
