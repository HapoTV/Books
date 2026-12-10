import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { ThemeProvider } from "next-themes";
import { AuthProvider, useAuth } from "@/context/AuthContext";
import { Layout } from "@/components/Layout";
import { InviteLanding, Loading, PublicOnly } from "./components/PublicOnly";
import PublicDocumentDownload from "./components/PublicDocumentDownload";
import Login from "@/pages/Login";
import PayResult from "@/pages/PayResult";
import Dashboard from "@/pages/Dashboard";
import Accounts from "@/pages/Accounts";
import Journals from "@/pages/Journals";
import JournalEditor from "@/pages/JournalEditor";
import Contacts from "@/pages/Contacts";
import Invoices from "@/pages/Invoices";
import InvoiceEditor from "@/pages/InvoiceEditor";
import RecurringInvoices from "@/pages/RecurringInvoices";
import RecurringBills from "@/pages/RecurringBills";
import Quotes from "@/pages/Quotes";
import QuoteEditor from "@/pages/QuoteEditor";
import Products from "@/pages/Products";
import FixedAssets from "@/pages/FixedAssets";
import Inventory from "@/pages/Inventory";
import ReorderReport from "@/pages/ReorderReport";
import AssetDisposals from "@/pages/AssetDisposals";
import Budget from "@/pages/Budget";
import AuditTrail from "@/pages/AuditTrail";
import TrialBalance from "@/pages/TrialBalance";
import Team from "@/pages/Team";
import Bills from "@/pages/Bills";
import BillEditor from "@/pages/BillEditor";
import PurchaseOrders from "@/pages/PurchaseOrders";
import SalesOrders from "@/pages/SalesOrders";
import Projects from "@/pages/Projects";
import ProjectDetail from "@/pages/ProjectDetail";
import OpeningBalances from "@/pages/OpeningBalances";
import ResetData from "@/pages/ResetData";
import ProfitLoss from "@/pages/ProfitLoss";
import BalanceSheet from "@/pages/BalanceSheet";
import { AgedReceivables, AgedPayables } from "@/pages/AgedReport";
import Consolidation from "@/pages/Consolidation";
import Settings from "@/pages/Settings";
import Banking from "@/pages/Banking";
import CashFlow from "@/pages/CashFlow";
import VATReport from "@/pages/VATReport";
import { Toaster } from "@/components/ui/sonner";

function Protected({ children }) {
  const { user } = useAuth();
  if (user === null) return <Loading />;
  if (user === false) return <Navigate to="/login" replace />;
  return <Layout>{children}</Layout>;
}

function InviteRoute() {
  return (
    <InviteLanding>
      <PublicOnly><Login /></PublicOnly>
    </InviteLanding>
  );
}

function App() {
  return (
    <div className="App">
      <ThemeProvider
        attribute="class"
        defaultTheme="light"
        enableSystem={false}
        storageKey="hapo_theme"
      >
        <BrowserRouter>
          <AuthProvider>
            <Routes>
              <Route path="/" element={<InviteRoute />} />
              <Route path="/login" element={<PublicOnly><Login /></PublicOnly>} />
              <Route path="/pay/result" element={<PayResult />} />
              <Route path="/api/public/documents/:token" element={<PublicDocumentDownload />} />
              <Route path="/dashboard" element={<Protected><Dashboard /></Protected>} />
              <Route path="/accounts" element={<Protected><Accounts /></Protected>} />
              <Route path="/journals" element={<Protected><Journals /></Protected>} />
              <Route path="/journals/new" element={<Protected><JournalEditor /></Protected>} />
              <Route path="/journals/:id" element={<Protected><JournalEditor /></Protected>} />
              <Route path="/contacts" element={<Protected><Contacts /></Protected>} />
              <Route path="/invoices" element={<Protected><Invoices /></Protected>} />
              <Route path="/invoices/new" element={<Protected><InvoiceEditor /></Protected>} />
              <Route path="/invoices/:id" element={<Protected><InvoiceEditor /></Protected>} />
              <Route path="/recurring-invoices" element={<Protected><RecurringInvoices /></Protected>} />
              <Route path="/recurring-bills" element={<Protected><RecurringBills /></Protected>} />
              <Route path="/quotes" element={<Protected><Quotes /></Protected>} />
              <Route path="/quotes/new" element={<Protected><QuoteEditor /></Protected>} />
              <Route path="/quotes/:id" element={<Protected><QuoteEditor /></Protected>} />
              <Route path="/products" element={<Protected><Products /></Protected>} />
              <Route path="/fixed-assets" element={<Protected><FixedAssets /></Protected>} />
              <Route path="/inventory" element={<Protected><Inventory /></Protected>} />
              <Route path="/reorder-report" element={<Protected><ReorderReport /></Protected>} />
              <Route path="/asset-disposals" element={<Protected><AssetDisposals /></Protected>} />
              <Route path="/budget" element={<Protected><Budget /></Protected>} />
              <Route path="/audit-trail" element={<Protected><AuditTrail /></Protected>} />
              <Route path="/trial-balance" element={<Protected><TrialBalance /></Protected>} />
              <Route path="/profit-loss" element={<Protected><ProfitLoss /></Protected>} />
              <Route path="/balance-sheet" element={<Protected><BalanceSheet /></Protected>} />
              <Route path="/aged-receivables" element={<Protected><AgedReceivables /></Protected>} />
              <Route path="/aged-payables" element={<Protected><AgedPayables /></Protected>} />
              <Route path="/cash-flow" element={<Protected><CashFlow /></Protected>} />
              <Route path="/vat-report" element={<Protected><VATReport /></Protected>} />
              <Route path="/banking" element={<Protected><Banking /></Protected>} />
              <Route path="/bills" element={<Protected><Bills /></Protected>} />
              <Route path="/bills/new" element={<Protected><BillEditor /></Protected>} />
              <Route path="/bills/:id" element={<Protected><BillEditor /></Protected>} />
              <Route path="/purchase-orders" element={<Protected><PurchaseOrders /></Protected>} />
              <Route path="/sales-orders" element={<Protected><SalesOrders /></Protected>} />
              <Route path="/projects" element={<Protected><Projects /></Protected>} />
              <Route path="/projects/:id" element={<Protected><ProjectDetail /></Protected>} />
              <Route path="/opening-balances" element={<Protected><OpeningBalances /></Protected>} />
              <Route path="/reset-data" element={<Protected><ResetData /></Protected>} />
              <Route path="/consolidation" element={<Protected><Consolidation /></Protected>} />
              <Route path="/settings" element={<Protected><Settings /></Protected>} />
              <Route path="/team" element={<Protected><Team /></Protected>} />
              <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
            <Toaster position="top-right" />
          </AuthProvider>
        </BrowserRouter>
      </ThemeProvider>
    </div>
  );
}

export default App;
