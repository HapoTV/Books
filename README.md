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

## Deployment preparation

The deployment target is **Vercel for the React frontend** and **Google Cloud Run for the FastAPI backend**, with Supabase PostgreSQL and Storage. This repository includes Vercel configuration, a Cloud Run container, CI checks, and a manually triggered Cloud Run deployment workflow. Project IDs, production domains, and credentials must be configured in the hosting dashboards; do not commit them.

### Vercel frontend

1. Create a Vercel project with the repository's `frontend` directory as its root and connect the repository. The [Vercel configuration](./frontend/vercel.json) builds the CRA site and routes client-side pages back to `index.html`; `frontend/package.json` pins the build to Node.js 24.
2. Set `REACT_APP_BACKEND_URL` to the Cloud Run service's HTTPS origin in the Vercel Production environment before building. Builds fail if the URL is missing or malformed, and Vercel builds require HTTPS. Add preview backend origins only if they are intentionally allowed by the backend CORS policy.

### Google Cloud Run backend

1. Create a Google Cloud project, enable Cloud Run, Cloud Build, Artifact Registry, and IAM APIs, and create an Artifact Registry Docker repository in the target region. Grant the Cloud Build service account permission to push images. Build an initial image with the repository's [backend Dockerfile](./backend/Dockerfile), using `backend` as the context:
   ```sh
   gcloud builds submit backend --project PROJECT_ID --tag REGION-docker.pkg.dev/PROJECT_ID/REPOSITORY/hapo-books-backend:bootstrap
   ```
2. Before starting the backend, apply migrations once from the `backend` directory with `alembic upgrade head`. Use a database connection reachable from the migration runner; Supabase recommends a direct connection for migrations where network access permits. CI also generates migration SQL without connecting to a database.
3. Configure the Cloud Run service using the built image. The container listens on Cloud Run's `PORT` and runs as a non-root user. Use a dedicated runtime service account and grant it Secret Manager access only to the secrets it needs. Enable public invocation so browsers can reach sign-in, invitation, and password-reset endpoints; the application must enforce user authentication and authorization. Keep all backend secrets in Google Secret Manager, never in the frontend or image.
4. Configure `SUPABASE_DB_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `JWT_SECRET`, `ADMIN_EMAIL`, Resend settings, `FRONTEND_URL`, `CORS_ORIGINS`, and `BACKEND_PUBLIC_URL`. Set `BACKEND_PUBLIC_URL` to the Cloud Run service's HTTPS origin; emailed invoice and quote download links use it to reach the backend's expiring, document-scoped download endpoint instead of the frontend SPA. Generate a random `JWT_SECRET` of at least 32 characters; the documented template value is deliberately rejected. The complete variable list and placeholders are in [backend/.env.example](./backend/.env.example). `ADMIN_PASSWORD` is only needed to create the bootstrap admin; remove that secret after the account has been created. Keep `ADMIN_EMAIL` configured. On Cloud Run, startup fails clearly if required settings or template values are missing, and rejects non-HTTPS or placeholder origins.
5. Configure `/api/health/ready` as both the startup and readiness probe, and `/api/health/live` as the liveness probe. The startup check ensures Cloud Run does not route traffic before the database and private Storage are ready.
6. For Cloud Run's default IPv4 egress, use the Supabase shared **session** pooler URL (port 5432) copied from the Supabase Connect dialog. The app uses `asyncpg` prepared statements and is not configured for Supabase transaction-pooler mode. Set `DB_POOL_SIZE` and `DB_MAX_OVERFLOW` for the Cloud Run instance limit; total possible connections are `max instances × (pool size + overflow)`, so keep that within the Supabase connection budget.
7. The first startup seeds the Hapo entities and chart of accounts only if the database has no entities. Confirm the target database before starting the service and temporarily limit the initial Cloud Run deployment to one instance to avoid concurrent bootstrap.
8. Leave `HAPO_SCHEDULER_ENABLED=false` until Cloud Run has at least one continuously running instance with instance-based CPU allocation, and scheduled job execution and run history have been verified. This scheduler runs in the API process and must not rely on CPU that Cloud Run allocates only while serving a request.
9. Configure and verify the Resend sender/domain and private Supabase Storage. Keep Paystack and AI features disabled until their production credentials and end-to-end flows have been tested.

### Manual Cloud Run releases

The [backend deployment workflow](./.github/workflows/deploy-backend.yml) runs only when manually dispatched from `main`; it does not deploy on every push. It offers separate `staging` and `production` targets and defaults to staging. Create and configure a Cloud Run service and Artifact Registry repository for each target, then create matching GitHub Actions environments named `staging` and `production`. In each GitHub environment, define these variables with values for that target: `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_ARTIFACT_REPOSITORY`, `CLOUD_RUN_SERVICE`, `GCP_WORKLOAD_IDENTITY_PROVIDER` (the full `projects/PROJECT_NUMBER/locations/global/workloadIdentityPools/POOL/providers/PROVIDER` resource name), and `GCP_SERVICE_ACCOUNT`.

Configure Workload Identity Federation for each environment without a long-lived service-account key. Restrict each identity provider to this repository, the `main` branch, and its matching GitHub environment (`staging` or `production`). The deployer identity needs permission to write images to that target's Artifact Registry repository, deploy its Cloud Run service, and act as its runtime service account. Protect the GitHub `production` environment with required reviewers; configure staging separately for non-production data. The workflow requires an existing Cloud Run service and updates only its image; configure its runtime identity, secrets, environment variables, scaling, and health probes in Cloud Run first. Database migrations remain a separate, deliberate step and are not run automatically during deployment.

### Release checks

- Copy [frontend/.env.example](./frontend/.env.example) only as a reference; set the actual Vercel build-time backend URL in the Vercel dashboard. Do not commit real credentials.
- Keep `FRONTEND_URL` and `CORS_ORIGINS` aligned with the exact deployed frontend origin(s); localhost defaults are enabled only outside Cloud Run.
- Before using real records, verify backups and a restore, monitoring/alerts, permissions and company isolation, and the accounting workflows with an accountant.

The backend's bootstrap administrator is created from `ADMIN_EMAIL` and `ADMIN_PASSWORD` only when that account does not already exist. Changing these variables does not reset an existing user's password; use the supported password recovery flow for a password change.

## Important limits and work still needed

- The current group reports do not remove transactions between Hapo companies or handle every group-accounting rule.
- Some sales and purchase documents support foreign currencies, but all seeded companies use ZAR as their main currency. Exchange-rate gains and losses when payments are made are not fully handled.
- Bank transactions are imported from files. The application does not connect directly to banks to download transactions.
- Payroll is not included.
- Files use private Supabase Storage, and the backend calls OpenAI directly for supported AI features.
- The Hapo-controlled scheduler is implemented but disabled by default. Deploy it with `HAPO_SCHEDULER_ENABLED=true`, verify its run history, then disable the legacy Emergent cron jobs.
- AI suggestions, bank matches, and generated documents must be checked before approval or use.
- Financial reports and VAT calculations should be checked by the responsible accountant before they are used for official reporting.
