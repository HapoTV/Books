import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, zarPlain, formatApiErrorDetail } from "../api";
import { useNavigate, useParams } from "react-router-dom";
import { Plus, Trash, ArrowLeft, FloppyDisk, CheckCircle } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);
const plusDays = (d) => { const x = new Date(); x.setDate(x.getDate() + d); return x.toISOString().slice(0, 10); };
const blankLine = () => ({ key: Math.random().toString(36).slice(2), description: "", quantity: 1, unit_price: "", account_id: "", tax_rate_id: "" });

export default function BillEditor() {
  const { activeEntityId, activeEntity } = useAuth();
  const navigate = useNavigate();
  const { id } = useParams();
  const isEdit = id && id !== "new";

  const [contacts, setContacts] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [taxRates, setTaxRates] = useState([]);
  const [contactId, setContactId] = useState("");
  const [issueDate, setIssueDate] = useState(today());
  const [dueDate, setDueDate] = useState(plusDays(30));
  const [reference, setReference] = useState("");
  const [orderNumber, setOrderNumber] = useState("");
  const [notes, setNotes] = useState("");
  const [currency, setCurrency] = useState("ZAR");
  const [exchangeRate, setExchangeRate] = useState(1);
  const [lines, setLines] = useState([blankLine()]);
  const [saving, setSaving] = useState(false);

  const CUR = { ZAR: "R", USD: "$", EUR: "€", GBP: "£" };
  const fmt = (n) => `${CUR[currency] || ""}${zarPlain(n)}`;
  const changeCurrency = async (cur) => {
    setCurrency(cur);
    if (cur === "ZAR") { setExchangeRate(1); return; }
    try {
      const r = await client.get(`/entities/${activeEntityId}/fx-rate`, { params: { currency: cur } });
      setExchangeRate(r.data.rate);
      toast.success(`Live rate ${cur}→ZAR ${r.data.rate} (${r.data.date})`);
    } catch (e) { setExchangeRate(""); toast.error("Couldn't fetch a live rate — enter the ZAR rate manually."); }
  };
  const rateInvalid = currency !== "ZAR" && !(parseFloat(exchangeRate) > 0);

  useEffect(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/contacts`, { params: { type: "supplier" } }).then((r) => setContacts(r.data));
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } })
      .then((r) => setAccounts(r.data.filter((a) => a.account_type === "expense" || a.account_type === "asset")));
    client.get(`/entities/${activeEntityId}/tax-rates`).then((r) => {
      setTaxRates(r.data);
      const vat = r.data.find((t) => t.rate_percent === 15) || r.data[0];
      setLines((ls) => ls.map((l) => ({ ...l, tax_rate_id: l.tax_rate_id || vat?.id || "" })));
    });
  }, [activeEntityId]);

  useEffect(() => {
    if (!isEdit || !activeEntityId) return;
    client.get(`/entities/${activeEntityId}/bills/${id}`).then((r) => {
      const b = r.data;
      setContactId(b.contact_id); setIssueDate(b.issue_date); setDueDate(b.due_date); setReference(b.reference || "");
      setOrderNumber(b.order_number || ""); setNotes(b.notes || "");
      setCurrency(b.currency || "ZAR"); setExchangeRate(b.exchange_rate || 1);
      setLines(b.lines.map((l) => ({ key: l.id, description: l.description, quantity: l.quantity, unit_price: l.unit_price, account_id: l.account_id, tax_rate_id: l.tax_rate_id || "" })));
    });
  }, [isEdit, id, activeEntityId]);

  const updateLine = (key, field, value) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, [field]: value } : l)));
  const addLine = () => setLines((ls) => [...ls, blankLine()]);
  const removeLine = (key) => setLines((ls) => (ls.length <= 1 ? ls : ls.filter((l) => l.key !== key)));

  const rateOf = (id2) => taxRates.find((t) => t.id === id2)?.rate_percent || 0;
  const subtotal = lines.reduce((s, l) => s + (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0), 0);
  const taxTotal = lines.reduce((s, l) => { const net = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0); return s + net * rateOf(l.tax_rate_id) / 100; }, 0);
  const total = subtotal + taxTotal;

  const build = (status) => ({
    contact_id: contactId, issue_date: issueDate, due_date: dueDate, reference, status,
    order_number: orderNumber.trim(), notes,
    currency, exchange_rate: parseFloat(exchangeRate) || 1,
    lines: lines.filter((l) => l.account_id && (parseFloat(l.unit_price) || 0) !== 0).map((l) => ({
      description: l.description, quantity: parseFloat(l.quantity) || 0, unit_price: parseFloat(l.unit_price) || 0,
      account_id: l.account_id, tax_rate_id: l.tax_rate_id || null,
    })),
  });

  const save = async (status) => {
    if (!contactId) return toast.error("Select a supplier");
    const body = build(status);
    if (body.lines.length === 0) return toast.error("Add at least one line with an amount and account");
    setSaving(true);
    try {
      if (isEdit) await client.put(`/entities/${activeEntityId}/bills/${id}`, body);
      else await client.post(`/entities/${activeEntityId}/bills`, body);
      toast.success(status === "awaiting" ? "Bill approved & posted to ledger" : "Bill saved as draft");
      navigate("/bills");
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="p-8 pb-28">
      <button onClick={() => navigate("/bills")} data-testid="back-to-bills" className="flex items-center gap-1.5 text-sm text-[#52525B] hover:text-[#002FA7] transition-colors duration-150 mb-4">
        <ArrowLeft size={16} weight="bold" /> Back to bills
      </button>
      <div className="mb-6">
        <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Accounts Payable</div>
        <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">{isEdit ? "Edit Bill" : "New Bill"}</h1>
        <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name} · {activeEntity?.base_currency}</p>
      </div>

      <div className="bg-white border border-[#E4E4E7] p-6 grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="md:col-span-2">
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Supplier</label>
          <select data-testid="bill-contact" value={contactId} onChange={(e) => setContactId(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
            <option value="">Select supplier…</option>
            {contacts.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Bill Date</label><input data-testid="bill-issue-date" type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
        <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Due Date</label><input data-testid="bill-due-date" type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Currency</label>
          <select data-testid="bill-currency" value={currency} onChange={(e) => changeCurrency(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
            {["ZAR", "USD", "EUR", "GBP"].map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        {currency !== "ZAR" && (
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Rate → ZAR</label>
            <input data-testid="bill-rate" type="number" step="0.0001" min="0" value={exchangeRate} onChange={(e) => setExchangeRate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" />
          </div>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7] border-t-0 p-6 grid grid-cols-1 md:grid-cols-3 gap-4">
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Our Order Number (PO)</label>
          <input data-testid="bill-order-number" value={orderNumber} onChange={(e) => setOrderNumber(e.target.value)} placeholder="PO we issued to supplier" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Reference</label>
          <input data-testid="bill-reference" value={reference} onChange={(e) => setReference(e.target.value)} placeholder="Optional" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Notes</label>
          <input data-testid="bill-notes" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Additional details shown on the PDF" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7] border-t-0">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7] bg-[#F8F9FA]">
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[26%]">Description</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[22%]">Expense Account</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[10%]">Qty</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[14%]">Unit Price</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[14%]">Tax</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[12%]">Amount</th>
              <th className="w-10"></th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => {
              const net = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0);
              return (
                <tr key={l.key} data-testid="bill-line" className="border-b border-[#F4F4F5]">
                  <td className="border-r border-[#F4F4F5]"><input data-testid="bill-line-description" value={l.description} onChange={(e) => updateLine(l.key, "description", e.target.value)} placeholder="Item / service" className="cell-input" /></td>
                  <td className="border-r border-[#F4F4F5]">
                    <select data-testid="bill-line-account" value={l.account_id} onChange={(e) => updateLine(l.key, "account_id", e.target.value)} className="cell-input">
                      <option value="">Account…</option>
                      {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                    </select>
                  </td>
                  <td className="border-r border-[#F4F4F5]"><input data-testid="bill-line-qty" type="number" step="1" min="0" value={l.quantity} onChange={(e) => updateLine(l.key, "quantity", e.target.value)} className="cell-input num" /></td>
                  <td className="border-r border-[#F4F4F5]"><input data-testid="bill-line-price" type="number" step="0.01" min="0" value={l.unit_price} onChange={(e) => updateLine(l.key, "unit_price", e.target.value)} placeholder="0.00" className="cell-input num" /></td>
                  <td className="border-r border-[#F4F4F5]">
                    <select data-testid="bill-line-tax" value={l.tax_rate_id} onChange={(e) => updateLine(l.key, "tax_rate_id", e.target.value)} className="cell-input">
                      <option value="">No tax</option>
                      {taxRates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                    </select>
                  </td>
                  <td className="border-r border-[#F4F4F5] px-3 text-sm text-right tabular">{fmt(net)}</td>
                  <td className="text-center"><button onClick={() => removeLine(l.key)} data-testid="remove-bill-line" disabled={lines.length <= 1} className="p-1.5 text-[#A1A1AA] hover:text-[#E11D48] disabled:opacity-30"><Trash size={15} weight="bold" /></button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <div className="p-3 flex items-center justify-between">
          <button onClick={addLine} data-testid="add-bill-line" className="flex items-center gap-1.5 text-sm font-medium text-[#002FA7] hover:text-[#00227A] transition-colors duration-150"><Plus size={15} weight="bold" /> Add line</button>
          <div className="w-64 space-y-1 text-sm">
            <div className="flex justify-between"><span className="text-[#52525B]">Subtotal</span><span className="tabular" data-testid="bill-subtotal">{fmt(subtotal)}</span></div>
            <div className="flex justify-between"><span className="text-[#52525B]">VAT</span><span className="tabular" data-testid="bill-tax">{fmt(taxTotal)}</span></div>
            <div className="flex justify-between font-chivo font-bold text-base border-t border-[#E4E4E7] pt-1 text-[#002FA7]"><span>Total</span><span className="tabular" data-testid="bill-total">{fmt(total)}</span></div>
            {currency !== "ZAR" && <div className="flex justify-between text-xs text-[#A1A1AA]"><span>≈ ZAR</span><span className="tabular">R {zarPlain(total * (parseFloat(exchangeRate) || 1))}</span></div>}
          </div>
        </div>
      </div>

      <div className="fixed bottom-0 left-0 md:left-56 right-0 bg-white border-t border-[#E4E4E7] px-8 py-3 flex items-center justify-between z-30">
        <div className="text-sm text-[#52525B]">Total payable: <span className="font-chivo font-bold text-[#09090B]">{fmt(total)}</span>{currency !== "ZAR" && <span className="text-[#A1A1AA]"> · ≈ R {zarPlain(total * (parseFloat(exchangeRate) || 1))}</span>}</div>
        <div className="flex items-center gap-3">
          <button onClick={() => save("draft")} disabled={saving} data-testid="save-bill-draft-button" className="flex items-center gap-2 border border-[#E4E4E7] hover:bg-[#F8F9FA] text-sm font-semibold px-5 py-2.5 transition-colors duration-150 disabled:opacity-50"><FloppyDisk size={16} weight="bold" /> Save Draft</button>
          <button onClick={() => save("awaiting")} disabled={saving || rateInvalid} data-testid="approve-bill-save-button" className="flex items-center gap-2 bg-[#002FA7] hover:bg-[#00227A] text-white text-sm font-semibold px-5 py-2.5 transition-colors duration-150 disabled:opacity-50"><CheckCircle size={16} weight="bold" /> Approve & Post</button>
        </div>
      </div>
    </div>
  );
}
