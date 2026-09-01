import React, { useMemo, useState } from "react";
import client, { formatApiErrorDetail } from "../api";
import { toast } from "sonner";
import { Sparkle, Trash } from "@phosphor-icons/react";

// Review + edit AI-extracted supplier-bill fields, then save as a DRAFT bill.
export default function AiBillImportModal({ extraction, entityId, suppliers, expenseAccounts, taxRates, fileName, onClose, onDone }) {
  const matchTax = (pct) => {
    const exact = taxRates.find((t) => Math.abs((t.rate_percent || 0) - (pct || 0)) < 0.01);
    if (exact) return exact.id;
    const zero = taxRates.find((t) => (t.rate_percent || 0) === 0);
    return zero ? zero.id : (taxRates[0]?.id || null);
  };

  const [contactId, setContactId] = useState(extraction.matched_contact_id || "__new__");
  const [newName, setNewName] = useState(extraction.supplier_name || "");
  const [invoiceNumber, setInvoiceNumber] = useState(extraction.invoice_number || "");
  const [issueDate, setIssueDate] = useState(extraction.issue_date || new Date().toISOString().slice(0, 10));
  const [dueDate, setDueDate] = useState(extraction.due_date || extraction.issue_date || new Date().toISOString().slice(0, 10));
  const [currency, setCurrency] = useState(extraction.currency || "ZAR");
  const [account, setAccount] = useState(expenseAccounts[0]?.id || "");
  const [lines, setLines] = useState(
    (extraction.lines || []).map((l) => ({
      description: l.description || "",
      quantity: l.quantity || 1,
      unit_price: l.unit_price || 0,
      tax_rate_id: matchTax(l.tax_percent),
    }))
  );
  const [saving, setSaving] = useState(false);

  const setLine = (i, patch) => setLines((ls) => ls.map((l, idx) => (idx === i ? { ...l, ...patch } : l)));
  const removeLine = (i) => setLines((ls) => ls.filter((_, idx) => idx !== i));

  const total = useMemo(
    () => lines.reduce((s, l) => {
      const net = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0);
      const rate = taxRates.find((t) => t.id === l.tax_rate_id);
      return s + net + net * ((rate?.rate_percent || 0) / 100);
    }, 0),
    [lines, taxRates]
  );

  const submit = async () => {
    if (contactId === "__new__" && !newName.trim()) { toast.error("Enter a supplier name"); return; }
    if (!account) { toast.error("Choose an expense account"); return; }
    if (lines.length === 0) { toast.error("At least one line is required"); return; }
    setSaving(true);
    try {
      let cid = contactId;
      if (contactId === "__new__") {
        const r = await client.post(`/entities/${entityId}/contacts`, {
          name: newName.trim(), type: "supplier", tax_number: extraction.supplier_tax_number || "", default_currency: currency,
        });
        cid = r.data.id;
      }
      let rate = 1.0;
      if (currency !== "ZAR") {
        try { const fx = await client.get(`/entities/${entityId}/fx-rate`, { params: { currency } }); rate = fx.data.rate || 1.0; } catch (e) { rate = 1.0; }
      }
      await client.post(`/entities/${entityId}/bills`, {
        contact_id: cid, bill_number: invoiceNumber, issue_date: issueDate, due_date: dueDate,
        currency, exchange_rate: rate, reference: "AI import", status: "draft",
        lines: lines.map((l) => ({
          description: l.description, quantity: parseFloat(l.quantity) || 0,
          unit_price: parseFloat(l.unit_price) || 0, account_id: account, tax_rate_id: l.tax_rate_id,
        })),
      });
      toast.success("Draft bill created — review and approve to post it.");
      onDone();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-3xl max-h-[90vh] overflow-auto fade-up" onClick={(e) => e.stopPropagation()} data-testid="ai-bill-review-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7] flex items-center gap-2">
          <Sparkle size={18} weight="fill" className="text-[#002FA7]" />
          <div>
            <h3 className="font-chivo font-bold text-lg tracking-tight">Review AI-extracted bill</h3>
            <p className="text-xs text-[#52525B] mt-0.5">From {fileName || "PDF"} · check the details, then save as a draft to approve later.</p>
          </div>
        </div>

        <div className="p-6 space-y-5">
          <div className="grid grid-cols-2 gap-4">
            <div className="col-span-2">
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Supplier</label>
              <select data-testid="ai-bill-supplier" value={contactId} onChange={(e) => setContactId(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="__new__">＋ Create new supplier</option>
                {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
              {contactId === "__new__" && (
                <input data-testid="ai-bill-new-supplier" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Supplier name" className="w-full mt-2 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
              )}
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Bill / Invoice #</label>
              <input data-testid="ai-bill-number" value={invoiceNumber} onChange={(e) => setInvoiceNumber(e.target.value)} placeholder="auto if blank" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Currency</label>
              <select data-testid="ai-bill-currency" value={currency} onChange={(e) => setCurrency(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                {["ZAR", "USD", "EUR", "GBP"].map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Issue date</label>
              <input data-testid="ai-bill-issue" type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Due date</label>
              <input data-testid="ai-bill-due" type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
            </div>
            <div className="col-span-2">
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Expense account (applied to all lines)</label>
              <select data-testid="ai-bill-account" value={account} onChange={(e) => setAccount(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                {expenseAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
              </select>
            </div>
          </div>

          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-[#52525B] mb-2">Line items</div>
            <table className="w-full border border-[#E4E4E7]">
              <thead>
                <tr className="border-b border-[#E4E4E7] bg-[#F8F9FA]">
                  {["Description", "Qty", "Unit price", "Tax", ""].map((h, i) => (
                    <th key={i} className={`px-2 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 0 ? "text-left" : "text-right"}`}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={i} className="border-b border-[#F4F4F5]">
                    <td className="px-2 py-1.5"><input data-testid={`ai-bill-line-desc-${i}`} value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} className="w-full px-2 py-1 border border-[#E4E4E7] text-sm focus-klein" /></td>
                    <td className="px-2 py-1.5 w-20"><input type="number" step="0.01" value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} className="w-full px-2 py-1 border border-[#E4E4E7] text-sm text-right focus-klein num" /></td>
                    <td className="px-2 py-1.5 w-28"><input type="number" step="0.01" value={l.unit_price} onChange={(e) => setLine(i, { unit_price: e.target.value })} className="w-full px-2 py-1 border border-[#E4E4E7] text-sm text-right focus-klein num" /></td>
                    <td className="px-2 py-1.5 w-28">
                      <select value={l.tax_rate_id || ""} onChange={(e) => setLine(i, { tax_rate_id: e.target.value })} className="w-full px-1 py-1 border border-[#E4E4E7] text-sm focus-klein">
                        {taxRates.map((t) => <option key={t.id} value={t.id}>{t.name || `${t.rate_percent}%`}</option>)}
                      </select>
                    </td>
                    <td className="px-2 py-1.5 w-8 text-right"><button onClick={() => removeLine(i)} className="p-1 text-[#E11D48] hover:bg-[#FEE2E2]"><Trash size={14} weight="bold" /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="text-right text-sm mt-2">Estimated total: <span className="font-bold tabular">{currency} {total.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span></div>
          </div>
        </div>

        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={submit} disabled={saving} data-testid="ai-bill-save" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">{saving ? "Saving…" : "Create Draft Bill"}</button>
        </div>
      </div>
    </div>
  );
}
