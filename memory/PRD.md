# Hapo Group Accounting Platform — PRD

## Original Problem Statement
Multi-entity, double-entry accounting web application for Hapo Group (holding company with 6 operating subsidiaries + the Group holding entity). Each subsidiary keeps independent books; the Group entity gets consolidated read access with intercompany elimination (later stages). Target feature parity with modern cloud accounting software, built as an original system. Staged build (Stage 1 → Stage 7), testing each stage before the next.

## Architecture
- **Frontend**: React 19 + Tailwind, Chivo/IBM Plex Sans fonts, Phosphor icons, Recharts, Framer Motion. Swiss/high-contrast design (Klein blue #002FA7).
- **Backend**: FastAPI, REST under `/api`. `server.py` (routes), `auth.py` (JWT), `seed_data.py` (entities + standard COA).
- **Database**: MongoDB (motor). Collections: users, entities, user_entity_roles, chart_of_accounts, journal_entries (lines embedded), audit_log.
- **Auth**: JWT email/password (bcrypt). Token in localStorage (`hapo_token`) + httpOnly cookies. RBAC per entity: owner/admin/accountant/bookkeeper/viewer.
- **Currency**: ZAR (R) for all entities.

## User Personas
- **Owner/Admin** (e.g. dumile@hapogroup.co.za): full access to all 7 entities.
- **Accountant/Bookkeeper**: post journals, manage COA on assigned entities.
- **Viewer**: read-only across assigned entities.

## Core Requirements (static)
1. Every transaction resolves to a balanced journal entry (debits == credits enforced).
2. Standardized COA across all subsidiaries (shared 34-account template).
3. Row-level entity isolation via user_entity_roles; Group entity aggregates subsidiaries (later stages).
4. Ledger (journal_entries) is single source of truth.

## Implemented (2026-06)
### Stage 1 — Foundation ✅ (tested 100%)
- JWT auth: register/login/logout/me. Seeded owner on all 7 entities.
- 7 entities seeded (Hapo Electronics, Media, Payment Solutions, Technology, Cloud Solutions, Energy Solutions + Hapo Group holding), ZAR, fiscal year start 03-01, subsidiaries linked to Group parent.
- Top-nav Entity Switcher (holding vs subsidiary badges).
- Chart of Accounts CRUD (34-account standard template per entity), search + type filter, duplicate-code rejection, soft-delete when referenced by ledger.
- Manual Journal Entry editor: seamless line grid, live sticky balance bar (Balanced/Out-of-balance), strict debit==credit + ≥2 lines validation, draft/posted status, auto reference JE-#####.
- Journal Entries list: filter by date range + status, expandable line detail, edit.
- Dashboard: metric cards (assets/liabilities/revenue/expenses), net income, balances chart, recent entries.
- PDF + Excel export for COA and Journal Entries.

### Stage 2 (partial) — Sales & Contacts + Reporting/Admin ✅ (tested 100%)
- **Contacts** CRUD (customer/supplier/both), search + type filter, delete blocked when invoices exist.
- **Sales Invoices**: line items with revenue account + VAT per line (seeded VAT 15% & Zero-Rated 0% per entity), live subtotal/VAT/total, draft vs Approve&Send. On send, auto-posts a balanced journal entry (Dr AR 1100 = total, Cr revenue = net, Cr VAT Output 2100 = tax). Status tracking (draft/sent/partial/paid/overdue/void), server-side tax-invoice PDF.
- **Payments**: record against sent invoices to a bank/cash account; posts Dr Bank / Cr AR journal; updates status partial/paid; overpayment rejected; void blocked once payments exist.
- **Trial Balance** report per entity as-of date (posted entries), balanced indicator, PDF + Excel export.
- **Bulk COA CSV import** (code,name,account_type,account_subtype) — upsert by code, invalid rows reported.
- **Team & Access**: owner/admin-only role matrix across all 7 entities; invite colleague (name/email/temp password + per-entity roles); change/remove roles per entity.

### Stage 2 remaining (P0 next)
- Bills (AP) mirror of invoices; supplier payments; recurring not yet.

## Prioritized Backlog (remaining)
- **P0 Stage 2**: Contacts CRUD; Sales invoices (line items, tax/line, auto-post JE, PDF); Bills (AP); Payments with auto-post.
- **P1 Stage 3**: Bank accounts CRUD; CSV import; bank reconciliation matching.
- **P1 Stage 4**: P&L, Balance Sheet, Trial Balance, Aged Receivables/Payables (PDF/Excel).
- **P2 Stage 5**: Recurring invoices/bills, multi-currency, bank feed rules, quotes→invoice, fixed assets/depreciation, basic inventory/COGS.
- **P2 Stage 6**: Group dashboard, consolidated P&L/BS, intercompany elimination, currency translation, consolidated cash flow.
- **P2 Stage 7**: VAT summary, budget vs actual, audit trail viewer, 2FA.

## Open Items to Confirm Before Stage 6
- Primary tax jurisdiction(s) — affects tax_rates + invoice compliance fields (SA VAT assumed for now).
- Whether any subsidiary is <100%-owned — determines minority interest logic.

## Known non-blockers / tech debt
- JE reference generation uses count (not concurrency-safe) — fine for now.
- server.py should be split into routers as it grows (Stage 2+).
