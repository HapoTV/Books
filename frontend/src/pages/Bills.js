import React, { useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar, formatApiErrorDetail } from "../api";
import { Link } from "react-router-dom";
import { Plus, CheckCircle, Money, XCircle, FunnelSimple, FilePdf, Sparkle, Camera, Paperclip } from "@phosphor-icons/react";
import { toast } from "sonner";
import AiBillImportModal from "../components/AiBillImportModal";
import ScanReceiptModal from "../components/ScanReceiptModal";
import CameraCaptureModal from "../components/CameraCaptureModal";

const STATUS = ["all", "draft", "awaiting", "partial", "paid", "void"];

export default function Bills() {
  const { activeEntityId, activeEntity } = useAuth();
  const [bills, setBills] = useState([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState("all");
  const [payModal, setPayModal] = useState(null);
  const [banks, setBanks] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [expenseAccounts, setExpenseAccounts] = useState([]);
  const [taxRates, setTaxRates] = useState([]);
  const [extracting, setExtracting] = useState(false);
  const [aiExtraction, setAiExtraction] = useState(null);
  const [aiFileName, setAiFileName] = useState("");
  const fileRef = useRef(null);
  const [receiptExtraction, setReceiptExtraction] = useState(null);
  const [scanning, setScanning] = useState(false);
  const receiptRef = useRef(null);
  const [showCamera, setShowCamera] = useState(false);

  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = status !== "all" ? { status } : {};
    client.get(`/entities/${activeEntityId}/bills`, { params }).then((r) => { setBills(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId, status]);

  useEffect(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } })
      .then((r) => {
        setBanks(r.data.filter((a) => a.account_subtype === "bank" || a.account_subtype === "cash"));
        setExpenseAccounts(r.data.filter((a) => a.account_type === "expense"));
      });
    client.get(`/entities/${activeEntityId}/contacts`, { params: { type: "supplier" } }).then((r) => setSuppliers(r.data));
    client.get(`/entities/${activeEntityId}/tax-rates`).then((r) => setTaxRates(r.data));
  }, [activeEntityId]);

  const onPickPdf = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setAiFileName(f.name);
    setExtracting(true);
    try {
      const form = new FormData();
      form.append("file", f);
      const r = await client.post(`/entities/${activeEntityId}/bills/ai-extract`, form, { headers: { "Content-Type": "multipart/form-data" }, timeout: 120000 });
      setAiExtraction(r.data);
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not read that PDF.");
    } finally {
      setExtracting(false);
    }
  };

  const processReceiptFile = async (f) => {
    if (!f) return;
    setAiFileName(f.name);
    setScanning(true);
    try {
      const form = new FormData();
      form.append("file", f);
      const r = await client.post(`/entities/${activeEntityId}/receipts/ai-extract`, form, { headers: { "Content-Type": "multipart/form-data" }, timeout: 120000 });
      setReceiptExtraction(r.data);
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not read that receipt.");
    } finally {
      setScanning(false);
    }
  };

  const onPickReceipt = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    processReceiptFile(f);
  };

  const approve = async (b) => {
    try { await client.post(`/entities/${activeEntityId}/bills/${b.id}/approve`); toast.success(`${b.bill_number} approved & posted to ledger`); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const voidBill = async (b) => {
    if (!window.confirm(`Void ${b.bill_number}?`)) return;
    try { await client.post(`/entities/${activeEntityId}/bills/${b.id}/void`); toast.success("Bill voided"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const openPdf = (b) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/bills/${b.id}/pdf`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => window.open(URL.createObjectURL(blob), "_blank"));
  };
  const viewReceipt = (b) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/receipts/file?key=${encodeURIComponent(b.receipt_key)}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => window.open(URL.createObjectURL(blob), "_blank"))
      .catch(() => toast.error("Could not open the receipt."));
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Accounts Payable</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Supplier Bills</h1>
          <p className="text-[#52525B] text-sm mt-1">{bills.length} bills · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <div className="flex items-center gap-2">
            <input ref={fileRef} type="file" accept="application/pdf" className="hidden" onChange={onPickPdf} data-testid="ai-bill-file-input" />
            <input ref={receiptRef} type="file" accept="image/*,application/pdf" capture="environment" className="hidden" onChange={onPickReceipt} data-testid="scan-receipt-file-input" />
            <button onClick={() => receiptRef.current?.click()} disabled={scanning} data-testid="scan-receipt-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] transition-colors duration-150 disabled:opacity-50">
              <Sparkle size={16} weight="fill" /> {scanning ? "Reading receipt…" : "Scan Receipt"}
            </button>
            <button onClick={() => setShowCamera(true)} disabled={scanning} data-testid="camera-receipt-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] transition-colors duration-150 disabled:opacity-50">
              <Camera size={16} weight="fill" /> Use Camera
            </button>
            <button onClick={() => fileRef.current?.click()} disabled={extracting} data-testid="ai-import-bill-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] transition-colors duration-150 disabled:opacity-50">
              <Sparkle size={16} weight="fill" /> {extracting ? "Reading PDF…" : "Import from PDF"}
            </button>
            <Link to="/bills/new" data-testid="new-bill-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
              <Plus size={16} weight="bold" /> New Bill
            </Link>
          </div>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7] p-4 mb-4 flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2 text-[#52525B]"><FunnelSimple size={16} weight="bold" /><span className="text-xs font-semibold uppercase tracking-wider">Status</span></div>
        <div className="flex border border-[#E4E4E7]">
          {STATUS.map((s) => (
            <button key={s} data-testid={`bill-filter-${s}`} onClick={() => setStatus(s)} className={`px-3 py-2 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 border-r border-[#E4E4E7] last:border-0 ${status === s ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>{s}</button>
          ))}
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Bill #", "Supplier", "Issue", "Due", "Status", "Total", "Balance", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left ${i >= 5 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : bills.length === 0 ? <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No bills. Record your first supplier bill.</td></tr>
            : bills.map((b) => {
              const balance = b.total - (b.amount_paid || 0);
              return (
                <tr key={b.id} data-testid={`bill-row-${b.bill_number}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                  <td className="px-4 py-2.5 text-sm font-medium font-mono-plex">{b.bill_number}</td>
                  <td className="px-4 py-2.5 text-sm">{b.contact_name}</td>
                  <td className="px-4 py-2.5 text-sm tabular">{b.issue_date}</td>
                  <td className="px-4 py-2.5 text-sm tabular">{b.due_date}</td>
                  <td className="px-4 py-2.5"><StatusBadge status={b.status_display || b.status} /></td>
                  <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(b.total)}</td>
                  <td className="px-4 py-2.5 text-sm text-right tabular">{zar(balance)}</td>
                  <td className="px-4 py-2.5 text-right">
                    <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                      <button onClick={() => openPdf(b)} data-testid={`bill-pdf-${b.bill_number}`} className="p-1.5 hover:bg-[#E4E4E7]" title="PDF"><FilePdf size={15} weight="bold" /></button>
                      {b.receipt_key && (
                        <button onClick={() => viewReceipt(b)} data-testid={`bill-receipt-${b.bill_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#009951]" title="View attached receipt"><Paperclip size={15} weight="bold" /></button>
                      )}
                      {canEdit && b.status === "draft" && (
                        <>
                          <Link to={`/bills/${b.id}`} data-testid={`edit-bill-${b.bill_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7] text-xs font-semibold">Edit</Link>
                          <button onClick={() => approve(b)} data-testid={`approve-bill-${b.bill_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7]" title="Approve"><CheckCircle size={15} weight="bold" /></button>
                        </>
                      )}
                      {canEdit && ["awaiting", "partial"].includes(b.status) && (
                        <button onClick={() => setPayModal(b)} data-testid={`pay-bill-${b.bill_number}`} className="p-1.5 hover:bg-[#DCFCE7] text-[#009951]" title="Pay"><Money size={15} weight="bold" /></button>
                      )}
                      {canEdit && b.status !== "void" && b.status !== "paid" && (
                        <button onClick={() => voidBill(b)} data-testid={`void-bill-${b.bill_number}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Void"><XCircle size={15} weight="bold" /></button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {payModal && <PaymentModal bill={payModal} banks={banks} onClose={() => setPayModal(null)} onDone={() => { setPayModal(null); load(); }} entityId={activeEntityId} />}
      {aiExtraction && (
        <AiBillImportModal
          extraction={aiExtraction}
          entityId={activeEntityId}
          suppliers={suppliers}
          expenseAccounts={expenseAccounts}
          taxRates={taxRates}
          fileName={aiFileName}
          onClose={() => setAiExtraction(null)}
          onDone={() => { setAiExtraction(null); setStatus("draft"); load(); }}
        />
      )}
      {showCamera && (
        <CameraCaptureModal
          onClose={() => setShowCamera(false)}
          onCapture={(file) => { setShowCamera(false); processReceiptFile(file); }}
        />
      )}
      {receiptExtraction && (
        <ScanReceiptModal
          extraction={receiptExtraction}
          entityId={activeEntityId}
          suppliers={suppliers}
          expenseAccounts={expenseAccounts}
          payAccounts={banks}
          taxRates={taxRates}
          fileName={aiFileName}
          onClose={() => setReceiptExtraction(null)}
          onDone={() => { setReceiptExtraction(null); load(); }}
        />
      )}
    </div>
  );
}

function PaymentModal({ bill, banks, onClose, onDone, entityId }) {
  const outstanding = bill.total - (bill.amount_paid || 0);
  const [amount, setAmount] = useState(outstanding.toFixed(2));
  const [bank, setBank] = useState(banks[0]?.id || "");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    setSaving(true);
    try {
      await client.post(`/entities/${entityId}/bills/${bill.id}/payment`, { date, amount: parseFloat(amount), bank_account_id: bank, method: "eft" });
      toast.success("Payment recorded & posted"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-sm fade-up" onClick={(e) => e.stopPropagation()} data-testid="bill-payment-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Pay Bill — {bill.bill_number}</h3><p className="text-xs text-[#52525B] mt-1">Outstanding: {zar(outstanding)}</p></div>
        <div className="p-6 space-y-4">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Amount (R)</label><input data-testid="bill-payment-amount" type="number" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Pay from</label>
            <select data-testid="bill-payment-bank" value={bank} onChange={(e) => setBank(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
              {banks.map((b) => <option key={b.id} value={b.id}>{b.code} — {b.name}</option>)}
            </select>
          </div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Date</label><input data-testid="bill-payment-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={submit} disabled={saving || !bank} data-testid="bill-payment-submit" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">Record</button>
        </div>
      </div>
    </div>
  );
}

function StatusBadge({ status }) {
  const map = {
    paid: "border-[#009951] text-[#009951]", awaiting: "border-[#002FA7] text-[#002FA7]",
    partial: "border-[#D97706] text-[#D97706]", draft: "border-[#A1A1AA] text-[#A1A1AA]",
    overdue: "border-[#E11D48] text-[#E11D48]", void: "border-[#E11D48] text-[#E11D48]",
  };
  return <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${map[status] || map.draft}`}>{status}</span>;
}
