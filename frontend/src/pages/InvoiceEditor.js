import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, zarPlain, formatApiErrorDetail } from "../api";
import { useNavigate, useParams } from "react-router-dom";
import { Plus, Trash, ArrowLeft, FloppyDisk, PaperPlaneTilt } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);
const plusDays = (d) => { const x = new Date(); x.setDate(x.getDate() + d); return x.toISOString().slice(0, 10); };
const blankLine = () => ({ key: Math.random().toString(36).slice(2), description: "", quantity: 1, unit_price: "", account_id: "", tax_rate_id: "", inventory_item_id: "", product_id: "" });

export default function InvoiceEditor() {
  const { activeEntityId, activeEntity } = useAuth();
  const navigate = useNavigate();
  const { id } = useParams();
  const isEdit = id && id !== "new";

  const [contacts, setContacts] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [taxRates, setTaxRates] = useState([]);
  const [products, setProducts] = useState([]);
  const [contactId, setContactId] = useState("");
  const [issueDate, setIssueDate] = useState(today());
  const [dueDate, setDueDate] = useState(plusDays(30));
  const [reference, setReference] = useState("");
  const [customerPo, setCustomerPo] = useState("");
  const [notes, setNotes] = useState("");
  const [invoiceNumber, setInvoiceNumber] = useState("");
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
    client.get(`/entities/${activeEntityId}/contacts`, { params: { type: "customer" } }).then((r) => setContacts(r.data));
    client.get(`/entities/${activeEntityId}/products`).then((r) => setProducts(r.data)).catch(() => {});
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } })
      .then((r) => setAccounts(r.data.filter((a) => a.account_type === "revenue")));
    client.get(`/entities/${activeEntityId}/tax-rates`).then((r) => {
      setTaxRates(r.data);
      const vat = r.data.find((t) => t.rate_percent === 15) || r.data[0];
      setLines((ls) => ls.map((l) => ({ ...l, tax_rate_id: l.tax_rate_id || vat?.id || "" })));
    });
  }, [activeEntityId]);

  useEffect(() => {
    if (!isEdit || !activeEntityId) return;
    client.get(`/entities/${activeEntityId}/invoices/${id}`).then((r) => {
      const inv = r.data;
      setContactId(inv.contact_id); setIssueDate(inv.issue_date); setDueDate(inv.due_date); setReference(inv.reference || "");
      setCustomerPo(inv.customer_po_number || ""); setNotes(inv.notes || "");
      setCurrency(inv.currency || "ZAR"); setExchangeRate(inv.exchange_rate || 1);
      setLines(inv.lines.map((l) => ({ key: l.id, description: l.description, quantity: l.quantity, unit_price: l.unit_price, account_id: l.account_id, tax_rate_id: l.tax_rate_id || "", inventory_item_id: l.inventory_item_id || "", product_id: l.product_id || "" })));
    });
  }, [isEdit, id, activeEntityId]);

  const updateLine = (key, field, value) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, [field]: value } : l)));
  const pickProduct = (key, productId) => {
    const p = products.find((x) => x.id === productId);
    setLines((ls) => ls.map((l) => (l.key === key ? {
      ...l, product_id: productId,
      description: p ? (p.description || p.name) : l.description,
      unit_price: p ? p.sales_price : l.unit_price,
      account_id: p && p.sales_account_id ? p.sales_account_id : l.account_id,
      tax_rate_id: p && p.tax_rate_id ? p.tax_rate_id : l.tax_rate_id,
      inventory_item_id: p ? (p.inventory_item_id || "") : l.inventory_item_id,
    } : l)));
  };
  const addLine = () => setLines((ls) => [...ls, blankLine()]);
  const removeLine = (key) => setLines((ls) => (ls.length <= 1 ? ls : ls.filter((l) => l.key !== key)));

  const rateOf = (id2) => taxRates.find((t) => t.id === id2)?.rate_percent || 0;
  const subtotal = lines.reduce((s, l) => s + (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0), 0);
  const taxTotal = lines.reduce((s, l) => { const net = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0); return s + net * rateOf(l.tax_rate_id) / 100; }, 0);
  const total = subtotal + taxTotal;

  const build = (status) => ({
    contact_id: contactId, issue_date: issueDate, due_date: dueDate, reference, status,
    invoice_number: invoiceNumber.trim() || "",
    customer_po_number: customerPo.trim(), notes: notes,
    currency, exchange_rate: parseFloat(exchangeRate) || 1,
    lines: lines.filter((l) => l.account_id && (parseFloat(l.unit_price) || 0) !== 0).map((l) => ({
      description: l.description, quantity: parseFloat(l.quantity) || 0, unit_price: parseFloat(l.unit_price) || 0,
      account_id: l.account_id, tax_rate_id: l.tax_rate_id || null, inventory_item_id: l.inventory_item_id || null, product_id: l.product_id || null,
    })),
  });

  const save = async (status) => {
    if (!contactId) return toast.error("Select a customer");
    const body = build(status);
    if (body.lines.length === 0) return toast.error("Add at least one line with an amount and account");
    setSaving(true);
    try {
      if (isEdit) await client.put(`/entities/${activeEntityId}/invoices/${id}`, body);
      else await client.post(`/entities/${activeEntityId}/invoices`, body);
      toast.success(status === "sent" ? "Invoice sent & posted to ledger" : "Invoice saved as draft");
      navigate("/invoices");
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="p-8 pb-28">
      <button onClick={() => navigate("/invoices")} data-testid="back-to-invoices" className="flex items-center gap-1.5 text-sm text-[#52525B] hover:text-[#002FA7] transition-colors duration-150 mb-4">
        <ArrowLeft size={16} weight="bold" /> Back to invoices
      </button>
      <div className="mb-6">
        <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Accounts Receivable</div>
        <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">{isEdit ? "Edit Invoice" : "New Invoice"}</h1>
        <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name} · {activeEntity?.base_currency}</p>
      </div>

      <div className="bg-white border border-[#E4E4E7] p-6 grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="md:col-span-2">
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Customer</label>
          <select data-testid="invoice-contact" value={contactId} onChange={(e) => setContactId(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
            <option value="">Select customer…</option>
            {contacts.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Issue Date</label><input data-testid="invoice-issue-date" type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
        {!isEdit && <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Invoice # <span className="text-[#A1A1AA] normal-case">(optional — for past invoices)</span></label><input data-testid="invoice-number" value={invoiceNumber} onChange={(e) => setInvoiceNumber(e.target.value)} placeholder="Auto if blank" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein font-mono-plex" /></div>}
        <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Due Date</label><input data-testid="invoice-due-date" type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Currency</label>
          <select data-testid="invoice-currency" value={currency} onChange={(e) => changeCurrency(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
            {["ZAR", "USD", "EUR", "GBP"].map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        {currency !== "ZAR" && (
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Rate → ZAR</label>
            <input data-testid="invoice-rate" type="number" step="0.0001" min="0" value={exchangeRate} onChange={(e) => setExchangeRate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" />
          </div>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7] border-t-0 p-6 grid grid-cols-1 md:grid-cols-3 gap-4">
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Customer PO Number</label>
          <input data-testid="invoice-customer-po" value={customerPo} onChange={(e) => setCustomerPo(e.target.value)} placeholder="Client's PO reference" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Reference</label>
          <input data-testid="invoice-reference" value={reference} onChange={(e) => setReference(e.target.value)} placeholder="Optional" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Notes on invoice</label>
          <input data-testid="invoice-notes" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Additional details shown on the PDF" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7] border-t-0">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7] bg-[#F8F9FA]">
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[16%]">Item</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[20%]">Description</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[18%]">Revenue Account</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[8%]">Qty</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[12%]">Unit Price</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[12%]">Tax</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[10%]">Amount</th>
              <th className="w-10"></th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => {
              const net = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0);
              return (
                <tr key={l.key} data-testid="invoice-line" className="border-b border-[#F4F4F5]">
                  <td className="border-r border-[#F4F4F5]">
                    <select data-testid="line-item" value={l.product_id || ""} onChange={(e) => pickProduct(l.key, e.target.value)} className="cell-input">
                      <option value="">— none —</option>
                      {products.map((it) => <option key={it.id} value={it.id}>{it.code ? `${it.code} · ` : ""}{it.name}</option>)}
                    </select>
                  </td>
                  <td className="border-r border-[#F4F4F5]"><input data-testid="line-description" value={l.description} onChange={(e) => updateLine(l.key, "description", e.target.value)} placeholder="Item / service" className="cell-input" /></td>
                  <td className="border-r border-[#F4F4F5]">
                    <select data-testid="line-account" value={l.account_id} onChange={(e) => updateLine(l.key, "account_id", e.target.value)} className="cell-input">
                      <option value="">Account…</option>
                      {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                    </select>
                  </td>
                  <td className="border-r border-[#F4F4F5]"><input data-testid="line-qty" type="number" step="1" min="0" value={l.quantity} onChange={(e) => updateLine(l.key, "quantity", e.target.value)} className="cell-input num" /></td>
                  <td className="border-r border-[#F4F4F5]"><input data-testid="line-price" type="number" step="0.01" min="0" value={l.unit_price} onChange={(e) => updateLine(l.key, "unit_price", e.target.value)} placeholder="0.00" className="cell-input num" /></td>
                  <td className="border-r border-[#F4F4F5]">
                    <select data-testid="line-tax" value={l.tax_rate_id} onChange={(e) => updateLine(l.key, "tax_rate_id", e.target.value)} className="cell-input">
                      <option value="">No tax</option>
                      {taxRates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                    </select>
                  </td>
                  <td className="border-r border-[#F4F4F5] px-3 text-sm text-right tabular">{fmt(net)}</td>
                  <td className="text-center"><button onClick={() => removeLine(l.key)} data-testid="remove-invoice-line" disabled={lines.length <= 1} className="p-1.5 text-[#A1A1AA] hover:text-[#E11D48] disabled:opacity-30"><Trash size={15} weight="bold" /></button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <div className="p-3 flex items-center justify-between">
          <button onClick={addLine} data-testid="add-invoice-line" className="flex items-center gap-1.5 text-sm font-medium text-[#002FA7] hover:text-[#00227A] transition-colors duration-150"><Plus size={15} weight="bold" /> Add line</button>
          <div className="w-64 space-y-1 text-sm">
            <div className="flex justify-between"><span className="text-[#52525B]">Subtotal</span><span className="tabular" data-testid="invoice-subtotal">{fmt(subtotal)}</span></div>
            <div className="flex justify-between"><span className="text-[#52525B]">VAT</span><span className="tabular" data-testid="invoice-tax">{fmt(taxTotal)}</span></div>
            <div className="flex justify-between font-chivo font-bold text-base border-t border-[#E4E4E7] pt-1 text-[#002FA7]"><span>Total</span><span className="tabular" data-testid="invoice-total">{fmt(total)}</span></div>
            {currency !== "ZAR" && <div className="flex justify-between text-xs text-[#A1A1AA]"><span>≈ ZAR</span><span className="tabular">R {zarPlain(total * (parseFloat(exchangeRate) || 1))}</span></div>}
          </div>
        </div>
      </div>

      <div className="fixed bottom-0 left-0 md:left-56 right-0 bg-white border-t border-[#E4E4E7] px-8 py-3 flex items-center justify-between z-30">
        <div className="text-sm text-[#52525B]">Total due: <span className="font-chivo font-bold text-[#09090B]">{fmt(total)}</span>{currency !== "ZAR" && <span className="text-[#A1A1AA]"> · ≈ R {zarPlain(total * (parseFloat(exchangeRate) || 1))}</span>}</div>
        <div className="flex items-center gap-3">
          <button onClick={() => save("draft")} disabled={saving} data-testid="save-draft-button" className="flex items-center gap-2 border border-[#E4E4E7] hover:bg-[#F8F9FA] text-sm font-semibold px-5 py-2.5 transition-colors duration-150 disabled:opacity-50"><FloppyDisk size={16} weight="bold" /> Save Draft</button>
          <button onClick={() => save("sent")} disabled={saving || rateInvalid} data-testid="send-invoice-save-button" className="flex items-center gap-2 bg-[#002FA7] hover:bg-[#00227A] text-white text-sm font-semibold px-5 py-2.5 transition-colors duration-150 disabled:opacity-50"><PaperPlaneTilt size={16} weight="bold" /> Approve & Send</button>
        </div>
      </div>
    </div>
  );
}
