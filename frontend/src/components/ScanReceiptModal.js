import React, { useMemo, useState } from "react";
import client, { formatApiErrorDetail, zar } from "../api";
import { toast } from "sonner";
import { Sparkle, Receipt, FileText } from "@phosphor-icons/react";

// Review AI-extracted receipt, then save it as a DRAFT bill OR record it as a quick expense.
export default function ScanReceiptModal({ extraction, entityId, suppliers, expenseAccounts, payAccounts, taxRates, fileName, onClose, onDone }) {
  const [tab, setTab] = useState("expense");
  const [supplierName, setSupplierName] = useState(extraction.supplier_name || "");
  const [contactId, setContactId] = useState(extraction.matched_contact_id || "__new__");
  const [issueDate, setIssueDate] = useState(extraction.issue_date || new Date().toISOString().slice(0, 10));
  const [expenseAccount, setExpenseAccount] = useState(extraction.suggested_expense_account_id || expenseAccounts[0]?.id || "");
  const [payAccount, setPayAccount] = useState(payAccounts[0]?.id || "");
  const total = Number(extraction.total || 0);
  const [amount, setAmount] = useState(total || 0);
  const hasVat = Number(extraction.tax_total || 0) > 0;
  const [taxPercent, setTaxPercent] = useState(hasVat ? 15 : 0);
  const [saving, setSaving] = useState(false);

  const matchTax = (pct) => {
    const exact = taxRates.find((t) => Math.abs((t.rate_percent || 0) - (pct || 0)) < 0.01);
    return exact ? exact.id : (taxRates.find((t) => (t.rate_percent || 0) === 0)?.id || taxRates[0]?.id || null);
  };

  const lines = useMemo(() => (extraction.lines || []).map((l) => ({
    description: l.description || "", quantity: l.quantity || 1, unit_price: l.unit_price || 0, tax_percent: l.tax_percent || 0,
  })), [extraction.lines]);

  const saveExpense = async () => {
    if (!expenseAccount || !payAccount) return toast.error("Pick an expense account and a paid-from account");
    if (!(Number(amount) > 0)) return toast.error("Enter an amount");
    setSaving(true);
    try {
      await client.post(`/entities/${entityId}/expenses`, {
        date: issueDate, supplier_name: supplierName,
        expense_account_id: expenseAccount, payment_account_id: payAccount,
        amount: Number(amount), tax_percent: Number(taxPercent), description: supplierName || "Receipt expense",
        receipt_key: extraction.receipt_key || null, receipt_content_type: extraction.receipt_content_type || null,
      });
      toast.success("Expense recorded & posted to the ledger");
      onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  const saveBill = async () => {
    if (contactId === "__new__" && !supplierName.trim()) return toast.error("Enter a supplier name");
    if (!expenseAccount) return toast.error("Pick an expense account");
    setSaving(true);
    try {
      let cid = contactId;
      if (contactId === "__new__") {
        const r = await client.post(`/entities/${entityId}/contacts`, { name: supplierName.trim(), type: "supplier", tax_number: extraction.supplier_tax_number || "" });
        cid = r.data.id;
      }
      await client.post(`/entities/${entityId}/bills`, {
        contact_id: cid, bill_number: extraction.invoice_number || "", issue_date: issueDate,
        due_date: extraction.due_date || issueDate, currency: extraction.currency || "ZAR", exchange_rate: 1.0,
        reference: "Receipt scan", status: "draft",
        receipt_key: extraction.receipt_key || null, receipt_content_type: extraction.receipt_content_type || null,
        lines: (lines.length ? lines : [{ description: supplierName || "Receipt", quantity: 1, unit_price: total, tax_percent: 0 }])
          .map((l) => ({ description: l.description, quantity: parseFloat(l.quantity) || 1, unit_price: parseFloat(l.unit_price) || 0, account_id: expenseAccount, tax_rate_id: matchTax(l.tax_percent) })),
      });
      toast.success("Draft bill created — review and approve to post it.");
      onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-lg max-h-[90vh] overflow-auto fade-up" onClick={(e) => e.stopPropagation()} data-testid="scan-receipt-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7] flex items-center gap-2">
          <Sparkle size={18} weight="fill" className="text-[#002FA7]" />
          <div>
            <h3 className="font-chivo font-bold text-lg tracking-tight">Review scanned receipt</h3>
            <p className="text-xs text-[#52525B] mt-0.5">From {fileName || "photo"} · choose how to record it.</p>
          </div>
        </div>

        <div className="flex border-b border-[#E4E4E7]">
          <button onClick={() => setTab("expense")} data-testid="receipt-tab-expense" className={`flex-1 px-4 py-2.5 text-sm font-semibold flex items-center justify-center gap-1.5 ${tab === "expense" ? "border-b-2 border-[#002FA7] text-[#002FA7]" : "text-[#52525B]"}`}><Receipt size={15} /> Quick Expense</button>
          <button onClick={() => setTab("bill")} data-testid="receipt-tab-bill" className={`flex-1 px-4 py-2.5 text-sm font-semibold flex items-center justify-center gap-1.5 ${tab === "bill" ? "border-b-2 border-[#002FA7] text-[#002FA7]" : "text-[#52525B]"}`}><FileText size={15} /> Draft Bill</button>
        </div>

        <div className="p-6 space-y-4">
          {extraction.receipt_key && (
            <div className="flex items-center gap-2 text-xs bg-[#F0FDF4] border border-[#BBF7D0] text-[#009951] px-3 py-2" data-testid="receipt-attached-note">
              <Receipt size={14} weight="fill" /> Receipt image saved & will be attached for your records.
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <Field label="Supplier / Retailer"><input data-testid="receipt-supplier" value={supplierName} onChange={(e) => setSupplierName(e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
            <Field label="Date"><input data-testid="receipt-date" type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
          </div>

          <Field label="Expense account">
            <select data-testid="receipt-expense-account" value={expenseAccount} onChange={(e) => setExpenseAccount(e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
              {expenseAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
            </select>
            {extraction.suggested_expense_account_name && <p className="text-[11px] text-[#002FA7] mt-1 flex items-center gap-1"><Sparkle size={11} weight="fill" /> AI suggested {extraction.suggested_expense_account_name}</p>}
          </Field>

          {tab === "expense" ? (
            <>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Paid from (bank/cash)">
                  <select data-testid="receipt-pay-account" value={payAccount} onChange={(e) => setPayAccount(e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                    {payAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                  </select>
                </Field>
                <Field label="VAT %"><input data-testid="receipt-vat" type="number" value={taxPercent} onChange={(e) => setTaxPercent(e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
              </div>
              <Field label="Total amount (incl. VAT)"><input data-testid="receipt-amount" type="number" value={amount} onChange={(e) => setAmount(e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
              <button onClick={saveExpense} disabled={saving} data-testid="receipt-save-expense" className="w-full text-sm font-semibold text-white py-2.5 bg-[#002FA7] hover:bg-[#00227A] disabled:opacity-50">{saving ? "Saving…" : `Record expense ${zar(amount)}`}</button>
            </>
          ) : (
            <>
              <Field label="Supplier record">
                <select data-testid="receipt-bill-supplier" value={contactId} onChange={(e) => setContactId(e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                  <option value="__new__">＋ Create supplier "{supplierName || "New"}"</option>
                  {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </Field>
              <div className="bg-[#F8F9FA] border border-[#E4E4E7] px-3 py-2 text-xs text-[#52525B]">
                {(lines.length ? lines : [{ description: "Receipt total", unit_price: total }]).map((l, i) => (
                  <div key={i} className="flex justify-between py-0.5"><span className="truncate pr-2">{l.description || "Item"}</span><span className="tabular">{zar((l.quantity || 1) * (l.unit_price || 0) || total)}</span></div>
                ))}
              </div>
              <button onClick={saveBill} disabled={saving} data-testid="receipt-save-bill" className="w-full text-sm font-semibold text-white py-2.5 bg-[#002FA7] hover:bg-[#00227A] disabled:opacity-50">{saving ? "Saving…" : "Save as draft bill"}</button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }) {
  return <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{label}</label><div className="mt-1">{children}</div></div>;
}
