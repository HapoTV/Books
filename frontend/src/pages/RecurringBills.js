import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Plus, Trash, Play, Pause, ArrowsClockwise } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);

export default function RecurringBills() {
  const { activeEntityId, activeEntity } = useAuth();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showNew, setShowNew] = useState(false);
  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/recurring-bills`).then((r) => { setItems(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId]);

  const toggle = async (r) => {
    try {
      await client.put(`/entities/${activeEntityId}/recurring-bills/${r.id}`, {
        contact_id: r.contact_id, lines: r.lines, start_date: r.start_date, due_days: r.due_days,
        end_date: r.end_date, reference: r.reference, status: r.status === "active" ? "paused" : "active",
      });
      toast.success(r.status === "active" ? "Paused" : "Resumed"); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const runNow = async (r) => {
    try { const { data } = await client.post(`/entities/${activeEntityId}/recurring-bills/${r.id}/run-now`); toast.success(`Generated ${data.bill_number}`); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const del = async (r) => {
    if (!window.confirm("Delete this recurring schedule? Existing bills are kept.")) return;
    try { await client.delete(`/entities/${activeEntityId}/recurring-bills/${r.id}`); toast.success("Deleted"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Accounts Payable</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Recurring Bills</h1>
          <p className="text-[#52525B] text-sm mt-1">{items.length} schedules · auto-posted monthly · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <button onClick={() => setShowNew(true)} data-testid="new-recurring-bill-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <Plus size={16} weight="bold" /> New Recurring Bill
          </button>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Supplier", "Frequency", "Next Run", "Ends", "Status", "Amount", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 5 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : items.length === 0 ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No recurring bills. Schedule rent or subscriptions to post automatically each month.</td></tr>
            : items.map((r) => (
              <tr key={r.id} data-testid={`recurring-bill-row-${r.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                <td className="px-4 py-2.5 text-sm font-medium">{r.contact_name}</td>
                <td className="px-4 py-2.5 text-sm capitalize">{r.frequency}</td>
                <td className="px-4 py-2.5 text-sm tabular">{r.next_run_date}</td>
                <td className="px-4 py-2.5 text-sm tabular">{r.end_date || "—"}</td>
                <td className="px-4 py-2.5"><span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${r.status === "active" ? "border-[#009951] text-[#009951]" : "border-[#A1A1AA] text-[#A1A1AA]"}`}>{r.status}</span></td>
                <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(r.total)}</td>
                <td className="px-4 py-2.5 text-right">
                  {canEdit && (
                    <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                      <button onClick={() => runNow(r)} data-testid={`run-bill-now-${r.id}`} className="p-1.5 hover:bg-[#DCFCE7] text-[#009951]" title="Run now"><ArrowsClockwise size={15} weight="bold" /></button>
                      <button onClick={() => toggle(r)} data-testid={`toggle-recurring-bill-${r.id}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7]" title={r.status === "active" ? "Pause" : "Resume"}>{r.status === "active" ? <Pause size={15} weight="bold" /> : <Play size={15} weight="bold" />}</button>
                      <button onClick={() => del(r)} data-testid={`delete-recurring-bill-${r.id}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Delete"><Trash size={15} weight="bold" /></button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showNew && <NewRecurringBillModal entityId={activeEntityId} onClose={() => setShowNew(false)} onDone={() => { setShowNew(false); load(); }} />}
    </div>
  );
}

const blankLine = () => ({ key: Math.random().toString(36).slice(2), description: "", quantity: 1, unit_price: "", account_id: "", tax_rate_id: "" });

function NewRecurringBillModal({ entityId, onClose, onDone }) {
  const [contacts, setContacts] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [taxRates, setTaxRates] = useState([]);
  const [contactId, setContactId] = useState("");
  const [startDate, setStartDate] = useState(today());
  const [dueDays, setDueDays] = useState(30);
  const [endDate, setEndDate] = useState("");
  const [reference, setReference] = useState("");
  const [lines, setLines] = useState([blankLine()]);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    client.get(`/entities/${entityId}/contacts`, { params: { type: "supplier" } }).then((r) => setContacts(r.data));
    client.get(`/entities/${entityId}/accounts`, { params: { include_inactive: false } }).then((r) => setAccounts(r.data.filter((a) => a.account_type === "expense")));
    client.get(`/entities/${entityId}/tax-rates`).then((r) => {
      setTaxRates(r.data);
      const vat = r.data.find((t) => t.rate_percent === 15) || r.data[0];
      setLines((ls) => ls.map((l) => ({ ...l, tax_rate_id: l.tax_rate_id || vat?.id || "" })));
    });
  }, [entityId]);

  const updateLine = (key, field, value) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, [field]: value } : l)));
  const addLine = () => setLines((ls) => [...ls, blankLine()]);
  const removeLine = (key) => setLines((ls) => (ls.length <= 1 ? ls : ls.filter((l) => l.key !== key)));
  const rateOf = (id) => taxRates.find((t) => t.id === id)?.rate_percent || 0;
  const subtotal = lines.reduce((s, l) => s + (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0), 0);
  const taxTotal = lines.reduce((s, l) => { const net = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0); return s + net * rateOf(l.tax_rate_id) / 100; }, 0);

  const save = async () => {
    if (!contactId) return toast.error("Select a supplier");
    const body = {
      contact_id: contactId, start_date: startDate, due_days: parseInt(dueDays) || 30,
      end_date: endDate || null, reference, frequency: "monthly", status: "active",
      lines: lines.filter((l) => l.account_id && (parseFloat(l.unit_price) || 0) !== 0).map((l) => ({
        description: l.description, quantity: parseFloat(l.quantity) || 0, unit_price: parseFloat(l.unit_price) || 0,
        account_id: l.account_id, tax_rate_id: l.tax_rate_id || null,
      })),
    };
    if (body.lines.length === 0) return toast.error("Add at least one line with an amount and account");
    setSaving(true);
    try { await client.post(`/entities/${entityId}/recurring-bills`, body); toast.success("Recurring bill scheduled"); onDone(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-3xl fade-up max-h-[92vh] overflow-auto" onClick={(e) => e.stopPropagation()} data-testid="new-recurring-bill-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">New Recurring Bill</h3><p className="text-xs text-[#52525B] mt-1">Auto-generates & posts an approved supplier bill every month from the start date.</p></div>
        <div className="p-6 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="md:col-span-2"><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Supplier</label>
              <select data-testid="recurring-bill-contact" value={contactId} onChange={(e) => setContactId(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="">Select supplier…</option>
                {contacts.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Start / Next</label><input data-testid="recurring-bill-start" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Due (days)</label><input data-testid="recurring-bill-due-days" type="number" min="0" value={dueDays} onChange={(e) => setDueDays(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">End date (optional)</label><input data-testid="recurring-bill-end" type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
            <div className="md:col-span-3"><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Reference</label><input data-testid="recurring-bill-reference" value={reference} onChange={(e) => setReference(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          </div>

          <div className="border border-[#E4E4E7]">
            <table className="w-full">
              <thead><tr className="border-b border-[#E4E4E7] bg-[#F8F9FA]">
                <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[28%]">Description</th>
                <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[24%]">Expense Account</th>
                <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[10%]">Qty</th>
                <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[16%]">Unit Price</th>
                <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[14%]">Tax</th>
                <th className="w-10"></th>
              </tr></thead>
              <tbody>
                {lines.map((l) => (
                  <tr key={l.key} data-testid="recurring-bill-line" className="border-b border-[#F4F4F5]">
                    <td className="border-r border-[#F4F4F5]"><input data-testid="rbline-description" value={l.description} onChange={(e) => updateLine(l.key, "description", e.target.value)} placeholder="Item / service" className="cell-input" /></td>
                    <td className="border-r border-[#F4F4F5]"><select data-testid="rbline-account" value={l.account_id} onChange={(e) => updateLine(l.key, "account_id", e.target.value)} className="cell-input"><option value="">Account…</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}</select></td>
                    <td className="border-r border-[#F4F4F5]"><input data-testid="rbline-qty" type="number" step="1" min="0" value={l.quantity} onChange={(e) => updateLine(l.key, "quantity", e.target.value)} className="cell-input num" /></td>
                    <td className="border-r border-[#F4F4F5]"><input data-testid="rbline-price" type="number" step="0.01" min="0" value={l.unit_price} onChange={(e) => updateLine(l.key, "unit_price", e.target.value)} placeholder="0.00" className="cell-input num" /></td>
                    <td className="border-r border-[#F4F4F5]"><select data-testid="rbline-tax" value={l.tax_rate_id} onChange={(e) => updateLine(l.key, "tax_rate_id", e.target.value)} className="cell-input"><option value="">No tax</option>{taxRates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></td>
                    <td className="text-center"><button onClick={() => removeLine(l.key)} data-testid="remove-recurring-bill-line" disabled={lines.length <= 1} className="p-1.5 text-[#A1A1AA] hover:text-[#E11D48] disabled:opacity-30"><Trash size={15} weight="bold" /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="p-3 flex items-center justify-between">
              <button onClick={addLine} data-testid="add-recurring-bill-line" className="flex items-center gap-1.5 text-sm font-medium text-[#002FA7] hover:text-[#00227A]"><Plus size={15} weight="bold" /> Add line</button>
              <div className="w-56 space-y-1 text-sm">
                <div className="flex justify-between"><span className="text-[#52525B]">Subtotal</span><span className="tabular">{zar(subtotal)}</span></div>
                <div className="flex justify-between"><span className="text-[#52525B]">VAT</span><span className="tabular">{zar(taxTotal)}</span></div>
                <div className="flex justify-between font-chivo font-bold text-base border-t border-[#E4E4E7] pt-1 text-[#002FA7]"><span>Total</span><span className="tabular" data-testid="recurring-bill-total">{zar(subtotal + taxTotal)}</span></div>
              </div>
            </div>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={save} disabled={saving} data-testid="save-recurring-bill-button" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">Schedule</button>
        </div>
      </div>
    </div>
  );
}
