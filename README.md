# Hapo Books

Hapo Books is an accounting and finance application for Hapo Group. It is designed to help Hapo's administrators manage the group's companies and review their financial activity.

Each company keeps separate financial records, and the holding company can view combined figures through group reports.

## Who Hapo Books is for

Hapo Books is designed for Hapo Group staff who work with company finances, including finance teams, administrators, and managers who need to review financial activity and reports.

## Companies and group reporting

Each company has its own financial records, including accounts, customers, suppliers, sales, purchases, and reports. Users work within a selected company, helping keep each entity's activity separate. The holding company can also view combined figures through group reports.

## Accounting approach

Hapo Books uses double-entry bookkeeping: each accounting entry records equal debit and credit totals. It is designed primarily for South African businesses, with South African rand (ZAR) as the default currency and VAT-related accounts and reports.

## What Hapo Books can do

- **Manage group companies:** Switch between companies and keep their records separate.
- **Manage accounts:** Maintain each company's Chart of Accounts, opening balances, and journal entries.
- **Manage sales:** Store customer details and products or services. Create quotes, sales orders, invoices, recurring invoices, and customer statements. Record customer payments and send documents by email.
- **Manage purchases:** Store supplier details, create purchase orders and bills, record supplier payments, and set up recurring bills.
- **Track projects:** Record project budgets, time, and costs. Prepare invoices for work that has not yet been billed.
- **Manage stock:** Record stock items, receipts, adjustments, stock movements, average costs, and items that need reordering.
- **Manage fixed assets:** Keep an asset register, record depreciation, and track asset sales or write-offs.
- **Work with bank statements:** Import bank files, review transactions, match them to accounting records, and use rules to suggest categories.
- **Review financial reports:** View the Trial Balance, Profit & Loss, Balance Sheet, Cash Flow, VAT Summary, Budget vs Actual, aged customer invoices, aged supplier bills, asset disposals, and reorder needs. Several reports can be exported.
- **Use document assistance:** Extract details from bills, receipts, bank statements, and opening-balance documents. Users should check the extracted information against the original document.
- **Manage access and company details:** Assign roles for each company, manage company details and branding, review recorded actions, and control selected company data.
- **View group figures:** See combined group reports from the holding company.

## Example workflows

- **Sales:** Create quotes, sales orders, and invoices, record customer payments, and review receivables and financial reports.
- **Purchases:** Create a purchase order, record the supplier's bill, record payment, and review the resulting payable and financial reports.
- **Bank reconciliation:** Import a bank statement, review its transactions, match transactions to accounting records, and reconcile the statement.
- **Project billing:** Record project budgets, time, and costs, then prepare invoices for work that has not yet been billed.

## Main pages

The application includes:

- Dashboard
- Contacts and Products & Services
- Quotes, Sales Orders, Invoices, and Recurring Invoices
- Purchase Orders, Bills, and Recurring Bills
- Projects and Project Details
- Fixed Assets, Inventory, and Reorder Report
- Bank & Reconcile
- Chart of Accounts, Journal Entries, and Opening Balances
- Trial Balance, Profit & Loss, Balance Sheet, Cash Flow, VAT Summary, Budget vs Actual, Aged Receivables, Aged Payables, and Asset Disposals
- Audit Trail, Company Branding, Team & Access, Reset Company Data, and Group Consolidation

The exact actions available on a page depend on the user's role and the selected company.

## Technology

| Area | Technology |
|---|---|
| Website | React, JavaScript, and React Router |
| User interface | Tailwind CSS, Radix-based components, and Phosphor icons |
| Charts | Recharts |
| Server | Python and FastAPI |
| Data storage | Supabase PostgreSQL |
| Email | Resend |
| PDF documents | ReportLab and PyMuPDF |

## Important limits and work still needed

- The current group reports do not remove transactions between Hapo companies or handle every group-accounting rule.
- Some sales and purchase documents support foreign currencies, but all seeded companies use ZAR as their main currency. Exchange-rate gains and losses when payments are made are not fully handled.
- Bank transactions are imported from files. The application does not connect directly to banks to download transactions.
- Payroll is not included.
- Files use private Supabase Storage, and the backend calls OpenAI directly for supported AI features.
- The Hapo-controlled scheduler is implemented but disabled by default. Deploy it with `HAPO_SCHEDULER_ENABLED=true`, verify its run history, then disable the legacy Emergent cron jobs.
- AI suggestions, bank matches, and generated documents must be checked before approval or use.
- Financial reports and VAT calculations should be checked by the responsible accountant before they are used for official reporting.
