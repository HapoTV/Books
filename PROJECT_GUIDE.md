# Hapo Books — Project Guide

**Review date:** 11 November 2026

> This guide explains what the project appears to do based on the code. Mr D should review it and add or correct details about how the business wants each feature to work. This will help the developer understand the business rules and the application.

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
| **Company Branding** — `/settings` | Sets company details, logo, colour, and the details shown on documents. It also includes email reminders and the user's two-step sign-in setting. | Logo and file features still depend on the current file-storage service. Email settings in the app are not the same as setting up the server's email key. |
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
- **Sign-in:** Passwords are protected, and the app uses sign-in tokens and company-specific roles. Email code verification is optional.
- **Email:** The app sends email through the configured Resend account. The Emergent email option has been removed from the sending code. A local test email was received. Production email settings can be added when the app is deployed.
- **Files and AI:** Some logo, receipt, and document-reading features still use Emergent services. These have not all been moved to services controlled by Hapo.
- **Payments:** Paystack code is present. It needs account details, provider setup, and testing before payments should be used.
- **Scheduled tasks:** Some automatic invoices, bills, reminders, and depreciation depend on scheduled jobs. If the app moves away from Emergent hosting, these jobs need another scheduler.

## 5. What is done and what still needs work

### Features present in the project

- Separate records for multiple companies and a way to switch companies.
- Pages for sales, purchases, projects, stock, assets, banks, accounts, and reports.
- Supabase database setup and a tool for importing the old MongoDB export.
- Email sending through Resend. The local test was accepted by Resend and arrived in the inbox.

The earlier database import work reported 1,297 records imported and checked. This does not guarantee that the current app or a future production server is working correctly.

### Important work still to do

1. **Move file storage away from Emergent.** The local server could not start Emergent file storage successfully. Logo, receipt, and other file features may not work. Choose a new storage service, move existing files, update the app, and test uploads and downloads.
2. **Review other Emergent services.** Find every remaining use of Emergent for file storage or AI. Decide what to keep and what to replace.
3. **Set up automatic jobs outside Emergent if needed.** Recurring bills, invoices, reminders, and depreciation need a reliable scheduler and a way to check if jobs ran.
4. **Set up production when ready to deploy.** Add the required private settings to the hosting service, set the website and server addresses, turn on secure connections, and arrange database backups. Local settings do not automatically move to the hosted app.
5. **Improve the database structure.** Many records are still stored in a flexible JSON format. Plan a safer, clearer structure and test how to restore data from backups.
6. **Test full accounting work.** Test creating, approving, paying, voiding, and reconciling records. Check that the account entries and reports match what the accountant expects.
7. **Test user access and company privacy.** Check what each role can see and change, and make sure one company cannot see another company's private records without permission.
8. **Have an accountant check reports and VAT.** Confirm the report totals and VAT calculations before using them for official accounts or SARS submissions.
9. **Improve foreign-currency accounting.** The app can create some foreign-currency documents, but it does not yet fully record exchange-rate gains or losses when payments are made. Group currency conversion is also missing.
10. **Improve group reports.** The group view does not yet remove transactions between Hapo companies or handle all group accounting needs.
11. **Prepare the app for daily use.** Add tests, helpful error messages, monitoring, backups, restore instructions, and support notes.
12. **Keep the project limits clear.** The app does not currently have live bank connections or payroll.

## 6. Suggested next steps

While development is still happening:

1. Keep Supabase as the app's database and Resend as its email service.
2. Fix or replace Emergent file storage so logos, receipts, and documents can be tested.
3. Test the main sales, purchase, bank, stock, and report flows using safe test records.
4. Ask Mr D to explain any business rules that are missing or unclear.
5. Record problems and add tests so future changes do not break working features.
6. Plan hosting, automatic jobs, backups, and production settings when the project is ready to deploy.

Do not use **Reset Company Data** on real business records. Do not approve bills or other records just because AI filled in the form. Always check the source document and the resulting account entries.

## Conclusion: questions for Mr D

Before the developer changes sign-in, invitations, or permissions, Mr D should confirm the rules below. The answers will help the developer build the app the way Hapo needs it to work.

### Who can use the app?

1. **Is Hapo Books only for Hapo staff who are invited by an administrator?**

   Suggested rule: yes. People should not be able to create their own accounts from the sign-in page.

2. **Should Mr D be the main administrator?**

   Please confirm which account belongs to Mr D and whether only that account can add or remove other administrators.

3. **Can Mr D appoint sub-administrators?**

   If yes, what should they be allowed to manage? For example, can they invite staff, set permissions, or only manage selected companies?

4. **How should a new person join?**

   Suggested flow: Mr D enters their name and email in Team & Access, chooses what they can do, and sends an invitation link. The person opens that link, creates their own password, and can only use the pages and companies allowed by Mr D. Should the link expire after a set time or stop working after it is used once?

5. **How should access be removed or changed?**

   Who can disable a person, change their company access, or remove their role? Should the app keep a record of who made each change?

### What should each person be allowed to do?

6. **Which companies can each person access?**

   Should permissions be set separately for every subsidiary and for the holding company?

7. **Which actions should each role allow?**

   Please say who can view, add, edit, approve, post, void, export, invite people, change settings, and reset data. Should users have different permissions for sales, purchases, banking, reports, and administration?

8. **Who can create or change administrators?**

   Should this be limited to Mr D, or can he give that power to selected sub-administrators?

### Sign-in security

9. **Should every person enter an email OTP code every time they sign in?**

   Please confirm whether this is required for all accounts, including Mr D and sub-administrators. Also confirm how long a code should work and whether a user can request another code.

10. **What should happen if a person cannot access their email or forgets their password?**

    Please confirm who can help them regain access and how the app should check their identity.

11. **Should the app limit repeated failed sign-in attempts or temporarily lock an account?**

    Please confirm what the user should see and who can unlock the account.

### Other rules to confirm

12. **Which actions must be recorded in the audit trail?**

    Suggested examples: sign-in attempts, invitations, permission changes, changes to company details, approvals, posted or voided transactions, and data resets.

13. **Who may reset company data, and should this page be disabled outside development?**

    Resetting data permanently deletes records, so this needs a clear rule.

14. **Which features must work before Hapo Books is used for real company records?**

    Please confirm the priority for file uploads, email, scheduled invoices and bills, bank reconciliation, VAT reports, payments, backups, and group reports.

### Current app behaviour to check against these answers

- Public registration is disabled in the sign-in page and rejected by the server. A Super Admin invites new users by email and assigns their entity roles.
- An invitation link expires after seven days and can be used once. The invitee sets and confirms a password on the sign-in page; it must be at least eight characters and include an uppercase letter, a number, and a special character. The invited email is prefilled and cannot be changed.
- Users can request a password reset with a six-digit email code. Reset codes expire after ten minutes, have a five-attempt limit, and can only be used once. A successful reset signs out existing sessions; authenticator-app recovery is not available yet.
- Five incorrect passwords lock an account until a Super Admin unlocks it. Starting when three attempts remain, the sign-in page warns the user how many attempts remain and that a Super Admin must unlock the account after lockout. Unlock actions are available from Team & Access and recorded in the audit trail.
- Team actions let Super Admins resend pending invitations or delete another member's account and all role assignments. Deletion preserves historical transactions and audit records and cannot remove the current or primary Super Admin.
- When `FRONTEND_URL` is unset, local invitations use the requesting app's localhost origin; each computer opening that link must run the app locally against the same backend/database. Public invitation links still require HTTPS.
- Every sign-in, including a new user's first sign-in after accepting an invitation, requires a one-time email code. This requirement cannot be disabled in account settings.
- The app has several roles, but Mr D should confirm the exact permissions each role needs. The developer should enforce those rules on the server as well as hide or show actions in the website.
