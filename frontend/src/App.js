import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { AuthProvider, useAuth } from "@/context/AuthContext";
import { Layout } from "@/components/Layout";
import Login from "@/pages/Login";
import Dashboard from "@/pages/Dashboard";
import Accounts from "@/pages/Accounts";
import Journals from "@/pages/Journals";
import JournalEditor from "@/pages/JournalEditor";
import Contacts from "@/pages/Contacts";
import Invoices from "@/pages/Invoices";
import InvoiceEditor from "@/pages/InvoiceEditor";
import TrialBalance from "@/pages/TrialBalance";
import Team from "@/pages/Team";
import { Toaster } from "@/components/ui/sonner";

function Loading() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F4F4F5]">
      <div className="font-chivo font-black text-2xl tracking-tighter text-[#A1A1AA]">HAPO…</div>
    </div>
  );
}

function Protected({ children }) {
  const { user } = useAuth();
  if (user === null) return <Loading />;
  if (user === false) return <Navigate to="/login" replace />;
  return <Layout>{children}</Layout>;
}

function PublicOnly({ children }) {
  const { user } = useAuth();
  if (user === null) return <Loading />;
  if (user) return <Navigate to="/dashboard" replace />;
  return children;
}

function App() {
  return (
    <div className="App">
      <BrowserRouter>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<PublicOnly><Login /></PublicOnly>} />
            <Route path="/dashboard" element={<Protected><Dashboard /></Protected>} />
            <Route path="/accounts" element={<Protected><Accounts /></Protected>} />
            <Route path="/journals" element={<Protected><Journals /></Protected>} />
            <Route path="/journals/new" element={<Protected><JournalEditor /></Protected>} />
            <Route path="/journals/:id" element={<Protected><JournalEditor /></Protected>} />
            <Route path="/contacts" element={<Protected><Contacts /></Protected>} />
            <Route path="/invoices" element={<Protected><Invoices /></Protected>} />
            <Route path="/invoices/new" element={<Protected><InvoiceEditor /></Protected>} />
            <Route path="/invoices/:id" element={<Protected><InvoiceEditor /></Protected>} />
            <Route path="/trial-balance" element={<Protected><TrialBalance /></Protected>} />
            <Route path="/team" element={<Protected><Team /></Protected>} />
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
          <Toaster position="top-right" />
        </AuthProvider>
      </BrowserRouter>
    </div>
  );
}

export default App;
