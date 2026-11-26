# Hapo Books — Project Guide

**Review date:** 19 November 2026

> This guide describes the application and the business rules Mr D has confirmed. Remaining work and unresolved decisions are listed in Sections 5 and 6.

## 1. What is Hapo Books?

Hapo Books is an online accounting application for Hapo Group. It is designed to keep separate records for each company in the group and let authorised users switch between them. The holding company also has a page for viewing group figures.

The app is intended to help Hapo's administrators manage sales, purchases, bank statement imports, stock, assets, projects, and financial reports. These activities can affect a company's accounts.

The app is set up mainly for South African businesses. It uses South African rand (ZAR) and includes VAT-related accounts and a VAT report.

## 2. Pages and what they do

### Sign-in and main workspace

| **Dashboard** —  Shows a summary for the selected company: account totals, income, expenses, net income, recent journal entries, and low-stock warnings. It also links to a new journal entry. | The dashboard only shows the selected company. Empty results may mean there is no data, or that the data still needs checking. |
| **Company selector** — top bar | Switches between companies. | Always check the selected company before adding, changing, or reporting on information. |

### Sales

| **Contacts** — `/contacts` | Stores customer and supplier details. It can import contacts from a CSV file. | Keep contact details, especially email addresses, correct so documents can be sent to the right people. |
| **Products & Services** — `/products` | Stores goods and services, prices, tax settings, and the accounts used for sales and purchases. | These settings can be used to fill in quotes and invoices. Check the price, tax, and account settings before using an item. |
| **Quotes** — `/quotes` | Lists customer quotes. Users can make PDFs, send quotes, update their status, and turn them into invoices. | Turning a quote into an invoice creates a draft. Check the invoice before sending or posting it. |
| **New/Edit Quote** — `/quotes/new`, `/quotes/:id` | Creates or changes a quote, including the customer, dates, items, prices, and tax. | Check all details before sending the quote to a customer. |
| **Sales Orders** — `/sales-orders` | Records orders from customers and can make a PDF or create an invoice from an order. | An order is not the same as a completed sale. The invoice made from an order should be checked. |
| **Invoices** — `/invoices` | Shows customer invoices. Users can view PDFs, email invoices, send reminders, record payments, and import older invoices from CSV. | Imported invoices are meant to be checked as drafts. Check the customer, amounts, tax, and accounts before posting. Use the app's void process to correct a posted invoice; do not simply erase accounting records. |
| **New/Edit Invoice** — `/invoices/new`, `/invoices/:id` | Creates or changes an invoice. Users can add a customer, dates, items, tax, notes, a customer order number, currency, and exchange rate. | Check the invoice number, customer, dates, amounts, tax, and currency. Foreign-currency invoices are converted to ZAR for the accounts. The app does not yet fully handle exchange-rate gains or losses when the customer pays. |
| **Recurring Invoices** — `/recurring-invoices` | Stores invoice templates that can be used to create invoices repeatedly. There is also a manual run option. | Automatic creation needs a working scheduled-job service. Check that invoices are actually created; saving a template does not guarantee this. |

### Purchases and projects

| **Purchase Orders** — `/purchase-orders` | Records orders placed with suppliers. Users can make a PDF and create a draft bill from an order. | An order is not yet a bill or a posted expense. Check the bill made from it. |
| **Supplier Bills** — `/bills` | Lists supplier bills. Users can add a bill, view PDFs, record payments, approve or void bills, and use AI to read a bill from a PDF. | AI can make mistakes. Compare the extracted details to the real supplier document before approving the bill. |
| **New/Edit Bill** — `/bills/new`, `/bills/:id` | Creates or changes a supplier bill, including supplier, dates, items, tax, accounts, and supported currencies. | Check the supplier, amounts, tax, due date, and account choices. Approving a bill can affect the accounts and reports. |
| **Recurring Bills** — `/recurring-bills` | Stores templates for supplier bills that repeat. There is also a manual run option. | Automatic bill creation needs a working scheduler. Review bills after they are created. |
| **Projects** — `/projects` | Creates and lists projects, often linked to a customer and a budget. | Project information helps track work, but users must still check any bills and invoices created from it. |
| **Project details** — `/projects/:id` | Shows a project's totals and lets users add time and costs. It can make an invoice from work that has not yet been billed. | Check the time, costs, billable settings, budget, and invoice to avoid charging a customer twice. |

### Assets, stock, and banking


| **Fixed Assets** — `/fixed-assets` | Keeps a list of company assets, such as equipment. It tracks cost, value left, monthly depreciation, and disposals. | Depreciation and disposal can change the accounts. Check the asset cost, dates, account, and depreciation method before posting. |
| **Asset Disposals report** — `/asset-disposals` | Shows assets sold or written off during a selected period. It can be exported. | Check the report against the asset disposal records and supporting documents. |
| **Inventory** — `/inventory` | Tracks stock quantities, stock received, changes to stock, average cost, and stock movement history. | Stock changes can affect the accounts. Stock-linked invoices may reduce stock and record the cost of goods sold. Check quantities and item links. |
| **Reorder Report** — `/reorder-report` | Shows stock that may need to be reordered and suggests amounts. | This is only a guide. Check the actual stock and supplier before placing an order. |
| **Bank & Reconcile** — `/banking` | Stores bank accounts, imports bank statements or CSV files, and helps match bank lines to accounting records. Users can also set rules to suggest categories. | This is not a live bank connection. Check imported dates, amounts, signs, and duplicates. A suggested match is not final until a user checks and confirms it. |

### Accounts and journals

| **Chart of Accounts** — `/accounts` | Shows and manages the accounts used by the company. It can import accounts. | Account types and codes affect where transactions appear in reports. Ask an accountant before changing accounts already used by transactions. |
| **Journal Entries** — `/journals` | Shows manual and system-created accounting entries for the selected company. | Reports use these entries to calculate many account totals. Check unusual entries against their source documents. |
| **New/Edit Journal Entry** — `/journals/new`, `/journals/:id` | Creates or changes an entry with a date, description, and debit and credit lines. | Debit and credit totals must match. Write a clear reason for each manual entry and keep its supporting documents. |
| **Opening Balances** — `/opening-balances` | Adds the starting account balances when setting up a company. It can read a trial balance PDF to suggest values. | Check every suggested value against the approved previous-year trial balance before saving. |

### Reports

| **Trial Balance** — `/trial-balance` | Shows account balances on a selected date and can export them. | Equal debit and credit totals are a useful check, but do not prove that every transaction is correct. |
| **Profit & Loss** — `/profit-loss` | Shows income and expenses for a selected period. It can show previous-year figures when available. | Check the dates and make sure the records for the period are complete before using the report. |
| **Balance Sheet** — `/balance-sheet` | Shows what the company owns and owes on a selected date. | Check the account balances, opening figures, and related customer, supplier, bank, stock, and asset records. |
| **Cash Flow** — `/cash-flow` | Shows cash coming into and going out of the company over a period. | This is an accounting report, not a bank statement. Check it against bank records. |
| **VAT Summary / VAT201 Return** — `/vat-report` | Shows VAT figures for a selected month and can export them. | This helps prepare a VAT return but does not submit one to SARS. An accountant should check the figures and tax rules before filing. |
| **Budget vs Actual** — `/budget` | Lets users enter budgets and compare them with actual income or costs. | The report is only useful if the budgets are entered for the right accounts and months. |
| **Aged Receivables** — `/aged-receivables` | Shows how long customer invoices have been unpaid. | Check the results against customer balances and payments. |
| **Aged Payables** — `/aged-payables` | Shows how long supplier bills have been unpaid. | Check the results against supplier balances and payments. |

### Administration and group pages

| **Audit Trail** — `/audit-trail` | Shows a record of selected changes and actions in the app. | It may not record every action. Do not treat it as a complete external audit system until its coverage is confirmed. |
| **Company Branding** — `/settings` | Sets company details, logo, colour, and the details shown on documents. It also includes email reminders and sign-in security settings. | Logo and file features use Supabase Storage. Email settings in the app are not the same as setting up the server's email key. Authenticator-app codes are not yet available. |
| **Team & Access** — `/team` | Lets authorised users add colleagues and choose which companies each person can access and what they can do. | Give people only the access they need. Share temporary passwords safely and ask users to change them if the app supports that process. |
| **Reset Company Data** — `/reset-data` | Lets an owner or admin erase selected test or transaction data for one company. | This cannot be undone. Do not use it on real company records. Check the selected company and categories carefully first. |
| **Group Consolidation** — `/consolidation` | Shows combined figures for the group when the holding company is selected. | This is a basic combined view. It does not yet remove transactions between group companies or handle all group accounting rules. |

## 3. Common ways people use the app

### Making a sale and recording payment

1. Add or check the customer and the products or services.
2. Make a quote or sales order if needed.
3. Create an invoice and check it before sending.
4. Record the customer's payment.
5. Match the payment to an imported bank line.
6. Check the invoice, journal entry, customer balance, VAT report, and other financial reports.

An invoice may change sales, VAT, customer balances, and stock accounts. The exact results depend on the app's settings, so these steps need to be checked with real test cases.

### Recording a supplier purchase

1. Add or check the supplier and the accounts used for the purchase.
2. Make a purchase order if needed.
3. Enter the supplier bill, or use the PDF reader to make a draft.
4. Compare the bill with the supplier's document.
5. Approve the bill, record payment, and match the payment to the bank statement.
6. Check the bill, supplier balance, VAT report, and journal entries.

### Checking a bank statement

1. Choose the correct company and bank account.
2. Import the statement file.
3. Check dates, descriptions, amounts, and possible duplicate lines.
4. Review suggested matches and categories.
5. Confirm the right matches and make sure the final balance agrees with the bank statement.

### Checking the books for a period

1. Check the starting balances and journal entries.
2. Check bank accounts, customer invoices, supplier bills, stock, and assets.
3. Review the Trial Balance, VAT report, Profit & Loss, Balance Sheet, and Cash Flow for the same dates.
4. Investigate differences and keep the reports and supporting documents.
5. Use the Group Consolidation page only with its current limits in mind.

## 4. How the app is built

- **Website:** React and JavaScript. These build the pages and forms people use.
- **Server:** Python and FastAPI. It receives requests from the website and applies the app's rules.
- **Database:** Supabase PostgreSQL stores the app's records. For now, many records are stored in JSON-style columns to help move from the old database. The tables have not yet been fully redesigned for accounting.
- **Sign-in:** Passwords are protected, and the app uses sign-in tokens and company-specific roles. An email OTP is required at every sign-in; authenticator-app OTP is not yet implemented.
- **Email:** The app sends email through the configured Resend account. The Emergent email option has been removed from the sending code. A local test email was received. Production email settings can be added when the app is deployed.
- **Files and AI:** Files use the private Supabase Storage bucket. Bill, receipt, scanned bank-statement, transaction-categorization, and opening-balance AI features call OpenAI through the backend, configured with `OPENAI_API_KEY` and `OPENAI_MODEL`. AI results must be checked against the source documents.
- **Payments:** Paystack code is present. It needs account details, provider setup, and testing before payments should be used.
- **Scheduled tasks:** The backend scheduler is implemented with South Africa time, PostgreSQL run history, a cross-instance lease, and Super Admin monitoring/retry endpoints. It starts only when `HAPO_SCHEDULER_ENABLED=true`; deploy and verify it before disabling the legacy Emergent cron configuration. Email-job retries require delivery confirmation because messages can be resent.

## 5. Work still to do

This section lists unfinished validation, implementation, and go-live work only.

### Validate the integrations

1. **Test file storage through the app.** Eight referenced objects were copied to Supabase Storage and hash-verified; the one-time Emergent migration utility and its credential dependency have been removed. Verify company-logo and receipt uploads, downloads, and existing file references through the app.
2. **Test AI features through the app.** Use safe sample documents to verify bill and receipt extraction, scanned bank-statement extraction, transaction categorization, and opening-balance extraction. Compare results with the source and confirm errors are clear before relying on AI output.

### Complete security and business workflows

3. **Add authenticator-app OTP and recovery.** Implement per-user authenticator enrollment and verification, login challenges, one-use recovery codes, and a secure, audited process for users who lose access to their authenticator or email.
4. **Finalize role permissions and company isolation.** Define the actions each role can perform for each assigned company, enforce them on the backend, and test that users cannot access another company's data without permission.
5. **Implement high-value transaction approvals.** Add approval and rejection handling for the transactions Mr D specified, prevent unapproved items from being finalized, and audit each decision.
6. **Complete audit-trail coverage.** Verify that sign-in activity, invitations, access changes, company changes, financial actions, approvals, recovery, and data resets are recorded without storing passwords or OTP codes.
7. **Set a safe policy for Reset Company Data.** Decide who may use it and whether it must be disabled outside development; enforce and test that policy before production.

### Prepare for go-live

8. **Deploy and verify the Hapo scheduler.** Set `HAPO_SCHEDULER_ENABLED=true` in the deployed backend, confirm each of the five schedules and run-history/retry endpoints, then disable the legacy Emergent cron jobs. Keep the legacy triggers until the backend scheduler is confirmed operational.
9. **Configure and test Paystack.** Add production account settings and verify the payment flow before accepting real payments.
10. **Prepare production hosting and operations.** Configure private settings and HTTPS URLs, rotate development credentials, set up backups and a tested restore process, and add monitoring, useful error reporting, and support instructions.
11. **Complete accounting acceptance testing and accountant review.** Test creating, approving, paying, voiding, importing, and reconciling records. Verify account entries, bank reconciliation, reports, and VAT calculations before official use.

### Complete longer-term accounting and technical work

12. **Finish foreign-currency accounting.** Record exchange-rate gains and losses when foreign-currency invoices are settled and support group-currency conversion.
13. **Improve group reporting.** Add intercompany eliminations and verify the consolidated results against the group's accounting rules.
14. **Improve the database structure.** Plan and test a safer relational model to replace the current flexible JSON-style records, with a migration and restore plan.

Do not use **Reset Company Data** on real business records. Do not approve bills or other records just because AI filled in the form. Always check the source document and resulting account entries.

## 6. Decisions still needed from Mr D

Only the following requirements still need clarification:

1. **Role permissions:** For each staff role, specify which actions are allowed—view, create, edit, approve, post, void, export, and manage settings. Company access remains limited to the companies each person is invited to.
2. **High-value approvals:** Confirm exactly which transaction types require approval above R10,000, whether the threshold is calculated before or after VAT, and whether an appointed Super Admin may approve when Mr D is unavailable. Also confirm whether the creator may approve their own transaction.
3. **Authenticator policy:** Decide whether an enrolled user can sign in with either an email OTP or an authenticator code, or must provide both. Confirm the identity check for Mr D's assisted recovery when a user loses access to both methods.
4. **Company-data reset:** Confirm who may reset company data and whether the reset page should be unavailable outside development.
