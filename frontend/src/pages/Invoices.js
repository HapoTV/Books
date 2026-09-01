import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar, formatApiErrorDetail } from "../api";
import { Link } from "react-router-dom";
import { Plus, FilePdf, PaperPlaneTilt, Money, XCircle, FunnelSimple, UploadSimple, EnvelopeSimple, BellRinging } from "@phosphor-icons/react";
import { toast } from "sonner";
import { EmailComposeModal } from "../components/EmailComposeModal";

const STATUS = ["all", "draft", "sent", "partial", "paid", "void"];

export default function Invoices() {
  const { activeEntityId, activeEntity } = useAuth();
  const [invoices, setInvoices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState("all");
  const [payModal, setPayModal] = useState(null);
  const [emailModal, setEmailModal] = useState(null); // {doc, kind}
  const [banks, setBanks] = useState([]);

  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);
  const canImport = activeEntity && ["owner", "admin", "accountant"].includes(activeEntity.role);
  const fileRef = React.useRef(null);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = status !== "all" ? { status } : {};
    client.get(`/entities/${activeEntityId}/invoices`, { params }).then((r) => { setInvoices(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId, status]);

  useEffect(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } })
      .then((r) => setBanks(r.data.filter((a) => a.account_subtype === "bank" || a.account_subtype === "cash")));
  }, [activeEntityId]);

  const openPdf = (inv) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/invoices/${inv.id}/pdf`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((b) => { const u = URL.createObjectURL(b); const a = document.createElement("a"); a.href = u; a.download = `${inv.invoice_number}.pdf`; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 1500); });
  };

  const send = async (inv) => {
    try { await client.post(`/entities/${activeEntityId}/invoices/${inv.id}/send`); toast.success(`${inv.invoice_number} sent & posted to ledger`); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const voidInv = async (inv) => {
    if (!window.confirm(`Void ${inv.invoice_number}? This reverses its ledger entry.`)) return;
    try { await client.post(`/entities/${activeEntityId}/invoices/${inv.id}/void`); toast.success("Invoice voided"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  const onImport = async (e) => {
    const file = e.target.files?.[0]; e.target.value = "";
    if (!file) return;
    const text = await file.text();
    const rawLines = text.split(/\r?\n/).filter((l) => l.trim());
    if (rawLines.length < 2) return toast.error("CSV needs a header row plus at least one invoice row");
    const headers = rawLines[0].split(",").map((h) => h.trim().toLowerCase().replace(/^"|"$/g, ""));
    const idx = (name) => headers.indexOf(name);
    const need = ["invoice_number", "customer", "issue_date"];
    for (const n of need) if (idx(n) === -1) return toast.error(`Missing column: ${n}`);
    const rows = rawLines.slice(1).map((line) => {
      const c = line.split(",").map((x) => x.trim().replace(/^"|"$/g, ""));
      const g = (name) => (idx(name) >= 0 ? c[idx(name)] : "");
      return {
        invoice_number: g("invoice_number"), customer: g("customer"), issue_date: g("issue_date"),
        due_date: g("due_date") || "", description: g("description") || "",
        quantity: parseFloat(g("quantity")) || 1, unit_price: parseFloat((g("unit_price") || "0").replace(/[^0-9.-]/g, "")) || 0,
        account_code: g("account_code") || "", tax_percent: parseFloat(g("tax_percent")) || 0, status: "draft",
      };
    }).filter((r) => r.invoice_number && r.customer && r.issue_date);
    if (rows.length === 0) return toast.error("No valid rows found");
    try {
      const { data } = await client.post(`/entities/${activeEntityId}/invoices/import`, { rows });
      if (data.imported > 0) toast.success(`Imported ${data.imported} invoice(s) as drafts — review and approve each to post it.`);
      if (data.errors?.length) toast.error(`${data.errors.length} skipped: ${data.errors.slice(0, 3).map((x) => `${x.invoice_number} (${x.error})`).join("; ")}`);
      load();
    } catch (err) { toast.error(formatApiErrorDetail(err.response?.data?.detail)); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Accounts Receivable</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Sales Invoices</h1>
          <p className="text-[#52525B] text-sm mt-1">{invoices.length} invoices · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <div className="flex items-center gap-2">
            {canImport && (
              <>
                <input ref={fileRef} type="file" accept=".csv" className="hidden" onChange={onImport} data-testid="invoice-import-input" />
                <button onClick={() => fileRef.current?.click()} data-testid="import-invoices-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150">
                  <UploadSimple size={16} weight="bold" /> Import
                </button>
              </>
            )}
            <Link to="/invoices/new" data-testid="new-invoice-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
              <Plus size={16} weight="bold" /> New Invoice
            </Link>
          </div>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7] p-4 mb-4 flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2 text-[#52525B]"><FunnelSimple size={16} weight="bold" /><span className="text-xs font-semibold uppercase tracking-wider">Status</span></div>
        <div className="flex border border-[#E4E4E7]">
          {STATUS.map((s) => (
            <button key={s} data-testid={`invoice-filter-${s}`} onClick={() => setStatus(s)} className={`px-3 py-2 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 border-r border-[#E4E4E7] last:border-0 ${status === s ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>{s}</button>
          ))}
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Invoice #", "Customer", "Issue", "Due", "Status", "Total", "Balance", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left ${i >= 5 && i <= 6 ? "text-right" : ""} ${i === 7 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : invoices.length === 0 ? <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No invoices. Create your first invoice.</td></tr>
            : invoices.map((inv) => {
              const balance = inv.total - (inv.amount_paid || 0);
              return (
                <tr key={inv.id} data-testid={`invoice-row-${inv.invoice_number}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                  <td className="px-4 py-2.5 text-sm font-medium font-mono-plex">{inv.invoice_number}</td>
                  <td className="px-4 py-2.5 text-sm">{inv.contact_name}</td>
                  <td className="px-4 py-2.5 text-sm tabular">{inv.issue_date}</td>
                  <td className="px-4 py-2.5 text-sm tabular">{inv.due_date}</td>
                  <td className="px-4 py-2.5"><StatusBadge status={inv.status_display || inv.status} /></td>
                  <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(inv.total)}</td>
                  <td className="px-4 py-2.5 text-sm text-right tabular">{zar(balance)}</td>
                  <td className="px-4 py-2.5 text-right">
                    <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                      <button onClick={() => openPdf(inv)} data-testid={`invoice-pdf-${inv.invoice_number}`} className="p-1.5 hover:bg-[#E4E4E7]" title="PDF"><FilePdf size={15} weight="bold" /></button>
                      {canEdit && inv.status !== "void" && (
                        <button onClick={() => setEmailModal({ doc: inv, kind: "invoice" })} data-testid={`email-invoice-${inv.invoice_number}`} className="p-1.5 hover:bg-[#EEF2FF] text-[#002FA7]" title="Email invoice"><EnvelopeSimple size={15} weight="bold" /></button>
                      )}
                      {canEdit && ["sent", "partial"].includes(inv.status) && (
                        <button onClick={() => setEmailModal({ doc: inv, kind: "reminder" })} data-testid={`remind-invoice-${inv.invoice_number}`} className="p-1.5 hover:bg-[#FEF3C7] text-[#D97706]" title="Send payment reminder"><BellRinging size={15} weight="bold" /></button>
                      )}
                      {canEdit && inv.status === "draft" && (
                        <>
                          <Link to={`/invoices/${inv.id}`} data-testid={`edit-invoice-${inv.invoice_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7] text-xs font-semibold">Edit</Link>
                          <button onClick={() => send(inv)} data-testid={`send-invoice-${inv.invoice_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7]" title="Send"><PaperPlaneTilt size={15} weight="bold" /></button>
                        </>
                      )}
                      {canEdit && ["sent", "partial"].includes(inv.status) && (
                        <button onClick={() => setPayModal(inv)} data-testid={`pay-invoice-${inv.invoice_number}`} className="p-1.5 hover:bg-[#DCFCE7] text-[#009951]" title="Record payment"><Money size={15} weight="bold" /></button>
                      )}
                      {canEdit && inv.status !== "void" && inv.status !== "paid" && (
                        <button onClick={() => voidInv(inv)} data-testid={`void-invoice-${inv.invoice_number}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Void"><XCircle size={15} weight="bold" /></button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {payModal && <PaymentModal invoice={payModal} banks={banks} onClose={() => setPayModal(null)} onDone={() => { setPayModal(null); load(); }} entityId={activeEntityId} />}
      {emailModal && <EmailComposeModal entityId={activeEntityId} doc={emailModal.doc} kind={emailModal.kind} onClose={() => setEmailModal(null)} onSent={load} />}
    </div>
  );
}

function PaymentModal({ invoice, banks, onClose, onDone, entityId }) {
  const outstanding = invoice.total - (invoice.amount_paid || 0);
  const [amount, setAmount] = useState(outstanding.toFixed(2));
  const [bank, setBank] = useState(banks[0]?.id || "");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    setSaving(true);
    try {
      await client.post(`/entities/${entityId}/invoices/${invoice.id}/payment`, { date, amount: parseFloat(amount), bank_account_id: bank, method: "eft" });
      toast.success("Payment recorded & posted"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-sm fade-up" onClick={(e) => e.stopPropagation()} data-testid="payment-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Record Payment — {invoice.invoice_number}</h3><p className="text-xs text-[#52525B] mt-1">Outstanding: {zar(outstanding)}</p></div>
        <div className="p-6 space-y-4">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Amount (R)</label><input data-testid="payment-amount" type="number" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Bank Account</label>
            <select data-testid="payment-bank" value={bank} onChange={(e) => setBank(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
              {banks.map((b) => <option key={b.id} value={b.id}>{b.code} — {b.name}</option>)}
            </select>
          </div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Date</label><input data-testid="payment-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={submit} disabled={saving || !bank} data-testid="payment-submit" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">Record</button>
        </div>
      </div>
    </div>
  );
}

function StatusBadge({ status }) {
  const map = {
    paid: "border-[#009951] text-[#009951]", sent: "border-[#002FA7] text-[#002FA7]",
    partial: "border-[#D97706] text-[#D97706]", draft: "border-[#A1A1AA] text-[#A1A1AA]",
    overdue: "border-[#E11D48] text-[#E11D48]", void: "border-[#E11D48] text-[#E11D48]",
  };
  return <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${map[status] || map.draft}`}>{status}</span>;
}
