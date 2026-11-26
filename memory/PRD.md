# Hapo Group Accounting Platform — PRD

## Original Problem Statement
Multi-entity, double-entry accounting web application for Hapo Group (holding company with 6 operating subsidiaries + the Group holding entity). Each subsidiary keeps independent books; the Group entity gets consolidated read access. Target feature parity with modern cloud accounting software. Staged build, tested each stage before the next.

## Architecture
- **Frontend**: React 19 + Tailwind, Chivo/IBM Plex Sans, Phosphor icons, Recharts. Swiss/high-contrast (Klein blue #002FA7). Per-entity brand accent via `--brand` CSS var.
- **Backend**: FastAPI, REST under `/api`. `server.py` (routes), `auth.py` (JWT), `seed_data.py`, `storage.py` (private Supabase Storage), and `ai_service.py` (backend OpenAI calls).
- **Database**: Supabase PostgreSQL via SQLAlchemy async/asyncpg. The initial compatibility schema uses one JSONB-backed PostgreSQL table per former MongoDB collection; normalization and foreign-key constraints remain follow-up work.
- **Auth**: JWT email/password (bcrypt), token in localStorage `hapo_token` + cookies. RBAC per entity: owner/admin/accountant/bookkeeper/viewer.
- **Currency**: ZAR for all entities.
- **Scheduling**: Hapo-controlled scheduler in `backend/scheduler.py`, using the existing PostgreSQL `cron_runs` collection, a database lease, and Africa/Johannesburg schedules. It is disabled unless `HAPO_SCHEDULER_ENABLED=true`; legacy Emergent crons remain for cutover until the backend scheduler is deployed and verified.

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
- **Recurring Invoices**: `recurring_invoices` collection; GET/POST/PUT/DELETE + `/run-now`; scheduled daily at 08:00 SAST by the backend scheduler. The protected `/api/cron/recurring-invoices` endpoint remains for compatibility. Auto-generates & posts "sent" invoices. Page `/recurring-invoices` (Sales → Recurring).
- **VAT Summary**: `GET /api/entities/{id}/reports/vat-summary?month=YYYY-MM` (+ /export) — Output VAT (2100) vs Input VAT (1400), net, sales/purchases ex-VAT. Page `/vat-report` (Reports → VAT Summary), monthly picker.
- **Landing logo**: hapo logo (`frontend/public/hapo-logo.webp`) on Login page.

### Scheduled jobs and cutover
- The backend runs recurring invoices, recurring bills, and depreciation daily at 08:00 SAST; payment reminders at 09:00 SAST; and customer statements at 08:00 SAST on the first of each month.
- Super Admin endpoints expose job status, run history, failures, and explicit retries. Retrying requires confirming prior side effects; email jobs additionally require confirming possible duplicate delivery.
- `.emergent/crons.yml` is retained as a legacy trigger during deployment verification. Enable `HAPO_SCHEDULER_ENABLED=true` and verify the backend run history before disabling those legacy triggers.

### Stage 6 batch ✅ (tested 2026-06, iteration_7, 100%)
- **Quotes**: `quotes` collection; CRUD + `/send` `/accept` `/decline` `/convert` `/pdf`. Lifecycle draft→sent→accepted/declined→invoiced. Convert creates a DRAFT invoice (no posting until approved). Branded PDF via `_invoice_pdf(kind="quote")`. Pages `/quotes`, `/quotes/new`, `/quotes/:id` (Sales→Quotes).
- **VAT201 Return**: `reports/vat-summary` rewritten to SARS boxes (1 standard-rated, 2 zero-rated, 4 output VAT, 14 purchases, 15 input VAT, 20 net). Document-based (invoices & bills in period). Page `/vat-report` (Reports→VAT Summary), monthly picker, PDF/Excel.
- **Fixed Assets**: `fixed_assets` collection; straight-line monthly depreciation (Dr 6700 / Cr 1590). CRUD + `/run-depreciation` + cron `/api/cron/asset-depreciation`. Auto-stops when fully depreciated. Page `/fixed-assets` (Assets→Fixed Assets).
- **Recurring Bills**: `recurring_bills` collection mirroring recurring invoices; auto-posts approved supplier bills monthly. CRUD + `/run-now` + cron `/api/cron/recurring-bills`. Page `/recurring-bills` (Purchases→Recurring Bills).
- **Historical Invoice Import**: `POST /entities/{id}/invoices/import` — CSV rows grouped by invoice_number (multi-line), auto-creates unknown customers, maps account_code (default 4000) + tax_percent; posts JE when status=sent. "Import" button on Invoices page.

### Stage 7 batch ✅ (tested 2026-06, iteration_8, 95% — no blockers)
- **Asset Disposal**: `POST /fixed-assets/{id}/dispose` (Dr 1590 accumulated + Dr bank proceeds, Cr asset cost, gain/loss to 4200 Other Income). Marks asset disposed, stops depreciation. Dispose modal on Fixed Assets page (write-off or sale).
- **Reducing-Balance depreciation**: FixedAssetInput.method (straight_line/reducing_balance) + annual_rate; `_depreciate_one` computes book_value×rate/12 for RB. Modal toggle swaps life↔rate field.
- **Budget vs Actual**: `budgets` collection; GET/PUT budgets + `GET /reports/budget-variance` (revenue/expense budget vs actual per month). Page `/budget` (Reports→Budget vs Actual) with editable inputs + variance.
- **Audit Trail**: `_audit` helper + `audit_log` collection (schema action/table_name/record_id/label/detail/user_name); logged on invoice/bill create+void, journal create/update/void, quote/asset/budget actions, asset dispose. `GET /audit-log` with search + table_name + date range filters (all verified via curl). Page `/audit-trail` (Admin→Audit Trail).

### Stage 8 batch ✅ (tested 2026-06, iteration_9, 100%)
- **Inventory Tracking**: `inventory_items` collection (weighted-average cost). CRUD + `/inventory/{id}/receive` (Dr 1200 / Cr 2000 payable or 3300 opening; recomputes avg cost). InvoiceLineInput.inventory_item_id → `_post_invoice_journal` auto-posts COGS (Dr 5000 / Cr 1200 at avg cost) and decrements stock when invoice is sent. Page `/inventory` (Assets→Inventory); item picker on invoice lines auto-fills description + sales price.
- **Asset Disposals report**: `GET /reports/asset-disposals` (+ export) — proceeds, book value, gain/loss per period. Page `/asset-disposals` (Reports→Asset Disposals) with date range + PDF/Excel.
- **Full Audit Coverage**: `_audit` extended to invoice/bill payments, invoice send, bill approve, quote status changes + convert, inventory create/receive (on top of Stage-7 create/void). AuditTrail filter now includes `inventory`.

### Stage 9 batch ✅ (tested 2026-06, iteration_10, 100%)
- **Stock History**: `stock_movements` collection + `_record_movement` (opening/receipt/sale with running balance); `GET /inventory/{id}/movements`. History modal on Inventory page.
- **Low-Stock Alerts**: `reorder_level` on items; `list_inventory` adds `low_stock` flag; `GET /inventory/low-stock`. Amber "Low" badge on Inventory rows + Dashboard low-stock panel (shown only when items are at/below reorder level).

## Prioritized Backlog (remaining, P1/P2)

### Stage 10 batch ✅ (2026-06) — Templates, Products, Inventory upgrades, Multi-currency
- **Xero-style Quote & Invoice PDFs**: `_invoice_pdf` rewritten — logo top-right, TAX INVOICE/QUOTE title left, supplier block, client (left) + metadata (Invoice Date/Due/Number/Reference/VAT/Currency, right), zebra-striped line table (Description/Quantity/Unit Price/VAT/Amount {CUR}), totals (Subtotal/TOTAL VAT/TOTAL {CUR}), banking + Terms block, registered-office/company-reg footer. Verified via PDF render against attached Xero + Hapo templates.
- **Company Details**: `PUT /entities/{id}/company-details` (legal_name, address, tax_number, company_reg_no, registered_office, bank_* , invoice_terms, quote_terms). Settings page form. Feeds the PDF header/footer/banking/terms.
- **Products & Services**: `products` collection + CRUD (`/entities/{id}/products`). Fields: code, name, description, type, sales_price, sales_account_id, tax_rate_id, purchase_price, purchase_account_id, inventory_item_id, is_active. Page `/products` (Sales→Products & Services). Item picker added to Invoice & Quote editors (auto-fills description/price/account/tax/inventory link). `product_id` carried on invoice & quote lines.
- **Void Restocks**: voiding a stock-linked invoice returns sold qty to inventory (`void_restock` movement) — verified 45→35→45.
- **Stock Adjustments**: `POST /inventory/{id}/adjust` (write-off Dr 5000/Cr 1200, or increase reverse). Adjust modal on Inventory page.
- **Reorder Report**: `GET /reports/reorder` (+ export) — low items + suggested reorder qty (top-up to 2× reorder level) + est. cost. Page `/reorder-report` (Reports→Reorder Report).
- **Multi-Currency**: invoices & bills in USD/EUR/GBP. `GET /entities/{id}/fx-rate?currency=` (Frankfurter/ECB live rate). `exchange_rate` stored; document totals in foreign currency, GL posts ZAR (sale/purchase/VAT/AR/AP × rate; COGS stays ZAR). Payments convert at invoice rate. Currency + rate picker in Invoice/Bill editors with ZAR-equivalent. Verified USD 1000 @18.5 → GL 18,500 ZAR. NOTE: FX gain/loss on settlement NOT handled (rate fixed at document rate).

### Remaining (this session's requested batch)
- **P0 Purchase Orders**: PO for suppliers + Sales Orders for clients, convertible to bill/invoice.
- **P0 Project Tracking & Invoicing**: projects + time entries + linked costs, budget-vs-actual per project, invoice from unbilled time/costs.
- Opening-balance import and AI-assisted bill, receipt, bank-statement, categorisation, and opening-balance workflows are implemented; validate their results against source records before relying on them.

### Stage 12 batch ✅ (2026-06) — Email delivery, reminders, import-as-draft, manual entry
- **Email Quotes & Invoices (historical setup)**: At this stage, email used the Emergent-managed Resend integration. Routes `POST /entities/{id}/invoices/{id}/email`, `/quotes/{id}/email`, `/invoices/{id}/reminder` support an editable message in a branded template, with the recipient defaulting to the contact email. The current implementation sends through the Hapo Books Resend account only; the Emergent email fallback was removed in November 2026. See `backend/email_util.py`.
- **Payment Reminders**: manual bell button on sent/partial invoices + backend schedule at 09:00 SAST, emailing overdue invoices' contacts.
- **Import-as-draft**: CSV invoice import now stages every row as DRAFT (approve→send to post). Nothing hits the ledger until reviewed.
- **Manual past invoices**: optional Invoice # field on New Invoice + back-dated issue date.
- Rate-limit (429) & undeliverable (422) mapped to friendly errors; client-side email validation.
- NOTE: import auto-created contacts have no email — user must add one before emailing those.

### Earlier backlog
- **P1**: Multi-currency invoicing (exchange_rates table).
- **P2**: 2FA; Intercompany elimination; asset revaluation; FIFO costing option; stock adjustments/write-offs; restore stock on invoice void.

## Non-blocker tech debt (from code review, iteration_6)
- Blob download helpers (Bills.openPdf, VATReport.exportFile, Recurring runNow) use raw fetch without `response.ok` check — a 401/500 downloads an error page silently. Prefer axios `responseType:'blob'`.
- No dedup guard on bank_rules (entity_id, match_text, direction) — duplicates allowed; suggestion picks first match.
- Recurring toggle() resends full body to flip status — consider a dedicated pause/resume route.
- Per-row hover actions lack focus-visible variants (keyboard a11y).
- server.py monolithic (~2400 lines) — split into routers.

### Stage 13 batch ✅ (2026-06, iteration_13) — 4 P0 features + email link fix
- **Email link fix**: managed Resend proxy silently drops attachments; PDFs now delivered via a secure first-party download link (`document_tokens` collection, 60-day expiry, `GET /api/public/documents/{token}`) inside a unified branded email template with the company logo at top (`GET /api/public/entities/{id}/logo`). `render_email` rewritten (logo header + download button). Verified: send 200, link 200 PDF, logo 200.
- **AI PDF Invoice Import**: `POST /entities/{id}/bills/ai-extract` uses the backend OpenAI service to extract supplier, dates, line items, and totals for review in `AiBillImportModal.js` before creating a DRAFT bill.
- **Purchase & Sales Orders**: `purchase_orders`/`sales_orders` collections. CRUD + `/status` + `/convert` (PO→draft bill, SO→draft invoice) + `/pdf` (new PDF kinds). Pages `/purchase-orders`, `/sales-orders` + shared `OrderEditorModal.js`. Nav under Purchases/Sales.
- **Project Tracking & Invoicing**: `projects`/`time_entries`/`project_costs`. CRUD + `/summary` (budget/actual/variance/unbilled insights) + `/time` + `/costs` + `/invoice` (draft invoice from unbilled billable time+costs, marks invoiced). Pages `/projects`, `/projects/:id`. Nav "Projects".
- **Prior-Year Opening Balances**: `POST /entities/{id}/opening-balances` posts one balanced opening-balance JE (auto-plugs difference to Retained Earnings 3000, idempotent replace). `POST /opening-balances/ai-extract` uses the backend OpenAI service to read a prior-year trial balance PDF and match rows to the COA. Page `/opening-balances` (nav Ledger).

### Stage 14 batch ✅ (2026-06, iteration_14) — bank statements, invoice PO/notes, data reset
- **Invoice Customer PO + Notes**: `customer_po_number` + `notes` on invoices; shown on the PDF (Customer PO meta row + Notes block). Fields on New/Edit Invoice.
- **Bank statement PDF import (async job)**: `POST /entities/{id}/bank-accounts/{bank}/ai-extract` starts a background extraction job (`extract_jobs`), thread-offloaded so the app stays responsive; the frontend polls `GET .../ai-extract/{job_id}` then imports. Text PDFs use the deterministic parser; scanned PDFs use the backend OpenAI service.
- **Robust CSV import**: header-aware `parseBankCsv` supports Payments/Deposits/Bank-fees or Amount columns and DD/MM/YYYY, ISO or 'DD Mon YY' dates.
- **Delete statements**: imports tagged with `import_batch_id`+`statement_name`; `GET .../batches` + `DELETE .../batches/{batch_id}` (also removes categorisation JEs). "Statements" modal on the Reconcile view.
- **Reset Company Data (admin)**: `POST /entities/{id}/reset-data` {categories, confirm_name} (owner/admin, name-guarded). Page `/reset-data` (nav Admin → Reset Data). Categories: sales, purchases, bank_reconciliation, opening_balances, journal_entries, inventory, fixed_assets, projects, recurring, audit. Keeps COA/tax/contacts/products/settings.
- Cleaned all dev/test artifacts; PO/SO/opening-balance/project data on subsidiaries reset for real data entry.


### Stage 16 batch ✅ (2026-06, iteration_16) — Year-on-Year reports, Auto-Reconcile, PDF totals alignment
- **Year-on-Year P&L & Balance Sheet**: `_pl_data`/`_bs_data` return `prior` per line + `prior_total_*` + `has_prior`, sourced from the imported opening-balance TB (`_prior_year_map`). `ProfitLoss.js` & `BalanceSheet.js` render a "Prior Year" column beside "Current" (only when `has_prior`) + prior totals + % variance on P&L cards. Verified 6/6 pytest + UI.
- **Auto-Reconcile bank statements**: `_best_bank_match` + `list_bank_transactions` now attach `suggested_match` (best amount-exact posted JE on the bank GL, ranked by reference-in-description then date proximity, excluding already-matched JEs) to each unreconciled txn. Banking list shows a one-click "Match {ref}" button (`auto-match-{id}`). Verified end-to-end.
- **PDF totals alignment fix**: totals value column right edge now aligns with the line-items "Amount" column (added RIGHTPADDING 6 to the totals value column in `_invoice_pdf`). Visually verified on a rendered quote PDF.
- Tech-debt notes (non-blocking, from code review): `_best_bank_match` lacks source_type tie-break; `list_bank_transactions` loads all bank-GL JEs per request (could $nin used_ids); `_prior_year_map` uses find_one (fine while opening-balance JE is idempotent-single).

### Stage 17 batch ✅ (2026-06, iteration_17) — receipts, smart categorise, 2FA, contacts, bank PDF P0 fix
- **P0 Bank statement PDF fix**: `_parse_bank_pdf_text` deterministically parses text PDFs by aligning amounts with Payments, Deposits, Bank fees, and Balance headers. Scanned PDFs use the backend OpenAI service. Verified on a Standard Bank six-month statement: 450 transactions with matching totals and populated descriptions.
- **Receipt scanning**: `POST /entities/{id}/receipts/ai-extract` uses the backend OpenAI service for images and PDFs, then `_suggest_expense_account` proposes an account. `ScanReceiptModal` on Bills page ("Scan Receipt" button, camera capture) → choose **Quick Expense** (`POST /entities/{id}/expenses` → balanced JE Dr expense+VAT / Cr bank) or **Draft Bill**.
- **Smart Categorise**: `POST /entities/{id}/bank-transactions/{txn_id}/ai-categorize` uses the backend OpenAI service to suggest an expense or income account. "AI suggest" button in the reconcile Categorise tab.
- **Two-Factor Auth (email OTP)**: per-user `twofa_enabled`; login returns `{twofa_required}` and emails a 6-digit code (sha256-hashed in `otp_codes`, 10-min expiry, max 5 attempts). `POST /auth/2fa/verify` completes login; `POST /auth/2fa/toggle`. Login OTP step + Settings toggle (TwoFactorSection).
- **Contacts**: added `contact_person` + `postal_address` (name = Company Name; VAT = tax_number); CSV import (`POST /entities/{id}/contacts/import` + client `parseContactsCsv` + "Import CSV" button); delete now blocks with a clear message when linked to invoices OR bills.

### Stage 18 batch ✅ (2026-06, iteration_18) — Reconcile All, Learned Categories, Receipt Vault, Contact CSV template
- **Reconcile All**: `POST /entities/{id}/bank-accounts/{bank_id}/reconcile-all` auto-matches every unreconciled txn with an exact-amount ledger match (one-match-per-JE, `_best_bank_match`). Green "Reconcile All" button on the Reconcile view.
- **Learned Categories**: `category_memory` collection (`_desc_tokens`/`_record_category_memory`/`_learned_account`). `categorize_transaction` records the choice; `list_bank_transactions` surfaces a "(learned)" account suggestion instantly; `ai_categorize` returns `source:"memory"` (no AI) for known descriptions, `source:"ai"` otherwise.
- **Receipt Vault + camera**: `ai_extract_receipt` stores the receipt image/PDF in object storage after a successful read and returns `receipt_key`; `GET /entities/{id}/receipts/file?key=` serves it (entity-scoped). `receipt_key` persists on expenses & bills; paperclip button on Bills rows opens it. `CameraCaptureModal` (getUserMedia) enables phone/laptop camera capture; "Use Camera" button on Bills.
- **Contact CSV template**: "Template" button on Contacts downloads a ready-to-fill `contacts_template.csv`.

### Stage 19 (2026-06) — branding + custom email sender
- **Web app branding**: `public/index.html` title → "Hapo Group Accounts" (+ description); replaces the Emergent name on the browser tab.
- **Custom email sender (historical setup)**: This stage added the owner's Resend account and domain settings. At that time, the code fell back to the Emergent sender when Resend failed. That fallback has since been removed; the current code sends through Resend only and reports sending errors instead of switching providers.
- **Historical setup blocker**: The Resend key initially could not send from the intended domain. This was later resolved by configuring and verifying `mail.hapohub.co.za` in the user's Resend account.

### Stage 20 (2026-06) — redesigned emails + Resend sender/CC
- **Redesigned email templates**: shared modern shell (`_email_wrap`) — soft-grey canvas, rounded white card, accent header with brand + "ACCOUNTS" tag, prominent CTA button, tidy meta table, footer with the accounts contact + security note. Used by both `render_email` (invoices/quotes/bills) and the new `render_otp_email` (login codes). Passes the `_assert_safe_email` gate; both verified live via Resend.
- **Sender (historical setup)**: This stage configured the owner's Resend sender, Reply-To, and optional CC. The managed-sender fallback described at the time was later removed; the current implementation uses Resend only.

### Stage 21 (2026-11-05, iteration_19) — statements, reminder cadence, brand accents, Paystack (dormant)
- **Brand accents**: invoice/quote/reminder/statement emails use each entity's `brand_color` (Settings → Brand Colour) as accent.
- **Customer statements**: `POST /entities/{id}/contacts/{cid}/statement/email` (Receipt button on customer rows in Contacts) — table of open invoices, total outstanding, overdue highlight. Backend schedule at 08:00 SAST on the 1st for entities with `auto_statements`; run history is persisted in `cron_runs`.
- **Reminder cadence**: `_run_payment_reminders` only for entities with `auto_reminders`; sends highest reached 7/14/30-day stage once, tracked in `invoices.reminder_stages_sent`; stage-specific copy.
- **Settings → Customer Emails card**: per-company toggles (`PUT /entities/{id}/email-automation`) + online-payments status.
- **Statement PDF (2026-11-05)**: `_statement_pdf` (ReportLab, brand-colour header rule + table head, logo, customer block, total outstanding, open invoices w/ days overdue, ageing summary Current/1-30/31-60/61-90/90+, banking details, page footer) attached to every statement email (manual + monthly) as `Statement_{Customer}_{date}.pdf`. Rendered & visually verified; live send via Resend returned 200.
- **Statement Preview (2026-11-05)**: `GET /entities/{id}/contacts/{cid}/statement/pdf` (PDF download) and `?preview=true` (page PNGs via pymupdf, works on phones). Contacts → Receipt button opens `StatementModal` (preview pages, editable recipient, Download, Send Statement). Verified desktop + 390px.
- **Paystack Pay now (BUILT, DORMANT)**: `_make_pay_link` → `GET /api/public/pay/{token}` initializes Paystack (ZAR only) → `/pay/result` page verifies via `GET /api/public/pay/verify/{ref}`; webhook `POST /api/paystack/webhook` (HMAC sha512). Auto-posts payment to GL 1000 via `_apply_invoice_payment` (refactored out of record_payment). Activates only when `PAYSTACK_SECRET_KEY` is set — user will add later. Register webhook URL `{FRONTEND_URL}/api/paystack/webhook` in Paystack dashboard.

## Backlog
- P0: Add PAYSTACK_SECRET_KEY + register webhook, then test Pay now end-to-end.
- P2: Intercompany elimination, asset revaluation, FIFO costing, low-stock digest, 2FA enhancements; split server.py into routers.

- dumile@hapogroup.co.za / Hapo@2026 (owner, all 7 entities) — 2FA DISABLED. See test_credentials.md.
