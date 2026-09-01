import React, { useEffect, useMemo, useState } from "react";
import client, { formatApiErrorDetail } from "../api";
import { toast } from "sonner";
import { Plus, Trash } from "@phosphor-icons/react";

const today = () => new Date().toISOString().slice(0, 10);
const emptyLine = () => ({ description: "", quantity: 1, unit_price: 0, account_id: "", tax_rate_id: null, product_id: null });

// Shared editor for Purchase Orders (type='purchase') and Sales Orders (type='sales').
export default function OrderEditorModal({ type, entityId, order, contacts, accounts, taxRates, products, onClose, onSaved }) {
  const isPurchase = type === "purchase";
  const path = isPurchase ? "purchase-orders" : "sales-orders";
  const accountList = useMemo(
    () => accounts.filter((a) => (isPurchase ? a.account_type === "expense" : a.account_type === "revenue")),
    [accounts, isPurchase]
  );

  const [contactId, setContactId] = useState(order?.contact_id || "");
  const [orderNumber, setOrderNumber] = useState(order?.order_number || "");
  const [orderDate, setOrderDate] = useState(order?.order_date || today());
  const [deliveryDate, setDeliveryDate] = useState(order?.delivery_date || "");
  const [currency, setCurrency] = useState(order?.currency || "ZAR");
  const [reference, setReference] = useState(order?.reference || "");
  const [lines, setLines] = useState(
    order?.lines?.length
      ? order.lines.map((l) => ({ description: l.description, quantity: l.quantity, unit_price: l.unit_price, account_id: l.account_id, tax_rate_id: l.tax_rate_id, product_id: l.product_id }))
      : [{ ...emptyLine(), account_id: accountList[0]?.id || "" }]
  );
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!order && accountList.length && lines.every((l) => !l.account_id)) {
      setLines((ls) => ls.map((l) => ({ ...l, account_id: accountList[0].id })));
    }
  }, [accountList]); // eslint-disable-line

  const setLine = (i, patch) => setLines((ls) => ls.map((l, idx) => (idx === i ? { ...l, ...patch } : l)));
  const addLine = () => setLines((ls) => [...ls, { ...emptyLine(), account_id: accountList[0]?.id || "" }]);
  const removeLine = (i) => setLines((ls) => (ls.length > 1 ? ls.filter((_, idx) => idx !== i) : ls));

  const onPickProduct = (i, pid) => {
    const p = products.find((x) => x.id === pid);
    if (!p) { setLine(i, { product_id: null }); return; }
    setLine(i, {
      product_id: pid, description: p.name,
      unit_price: isPurchase ? (p.purchase_price || 0) : (p.sales_price || 0),
      account_id: (isPurchase ? p.purchase_account_id : p.sales_account_id) || accountList[0]?.id || "",
      tax_rate_id: p.tax_rate_id || null,
    });
  };

  const total = useMemo(
    () => lines.reduce((s, l) => {
      const net = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0);
      const rate = taxRates.find((t) => t.id === l.tax_rate_id);
      return s + net + net * ((rate?.rate_percent || 0) / 100);
    }, 0),
    [lines, taxRates]
  );

  const submit = async (status) => {
    if (!contactId) { toast.error(isPurchase ? "Choose a supplier" : "Choose a customer"); return; }
    if (lines.some((l) => !l.account_id)) { toast.error("Each line needs an account"); return; }
    setSaving(true);
    try {
      let rate = 1.0;
      if (currency !== "ZAR") {
        try { const fx = await client.get(`/entities/${entityId}/fx-rate`, { params: { currency } }); rate = fx.data.rate || 1.0; } catch (e) { rate = 1.0; }
      }
      const body = {
        contact_id: contactId, order_number: orderNumber, order_date: orderDate, delivery_date: deliveryDate,
        currency, exchange_rate: rate, reference, status,
        lines: lines.map((l) => ({ description: l.description, quantity: parseFloat(l.quantity) || 0, unit_price: parseFloat(l.unit_price) || 0, account_id: l.account_id, tax_rate_id: l.tax_rate_id, product_id: l.product_id })),
      };
      if (order) await client.put(`/entities/${entityId}/${path}/${order.id}`, body);
      else await client.post(`/entities/${entityId}/${path}`, body);
      toast.success(order ? "Order updated" : `${isPurchase ? "Purchase" : "Sales"} order created`);
      onSaved();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
    } finally {
      setSaving(false);
    }
  };

  const partyLabel = isPurchase ? "Supplier" : "Customer";

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-4xl max-h-[92vh] overflow-auto fade-up" onClick={(e) => e.stopPropagation()} data-testid="order-editor-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]">
          <h3 className="font-chivo font-bold text-lg tracking-tight">{order ? "Edit" : "New"} {isPurchase ? "Purchase Order" : "Sales Order"}</h3>
        </div>
        <div className="p-6 space-y-5">
          <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
            <div className="col-span-2 md:col-span-1">
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{partyLabel}</label>
              <select data-testid="order-contact" value={contactId} onChange={(e) => setContactId(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="">Select…</option>
                {contacts.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Order # (optional)</label>
              <input data-testid="order-number" value={orderNumber} onChange={(e) => setOrderNumber(e.target.value)} placeholder="auto" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Currency</label>
              <select data-testid="order-currency" value={currency} onChange={(e) => setCurrency(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                {["ZAR", "USD", "EUR", "GBP"].map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Order date</label>
              <input data-testid="order-date" type="date" value={orderDate} onChange={(e) => setOrderDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Delivery date</label>
              <input data-testid="order-delivery" type="date" value={deliveryDate} onChange={(e) => setDeliveryDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Reference</label>
              <input data-testid="order-reference" value={reference} onChange={(e) => setReference(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Line items</div>
              <button onClick={addLine} data-testid="order-add-line" className="flex items-center gap-1 text-xs font-semibold text-[#002FA7] hover:underline"><Plus size={13} weight="bold" /> Add line</button>
            </div>
            <table className="w-full border border-[#E4E4E7]">
              <thead>
                <tr className="border-b border-[#E4E4E7] bg-[#F8F9FA]">
                  {["Product", "Description", "Account", "Qty", "Unit price", "Tax", ""].map((h, i) => (
                    <th key={i} className={`px-2 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 3 && i <= 5 ? "text-right" : "text-left"}`}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={i} className="border-b border-[#F4F4F5]">
                    <td className="px-2 py-1.5 w-32">
                      <select value={l.product_id || ""} onChange={(e) => onPickProduct(i, e.target.value)} className="w-full px-1 py-1 border border-[#E4E4E7] text-xs focus-klein">
                        <option value="">—</option>
                        {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                      </select>
                    </td>
                    <td className="px-2 py-1.5"><input data-testid={`order-line-desc-${i}`} value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} className="w-full px-2 py-1 border border-[#E4E4E7] text-sm focus-klein" /></td>
                    <td className="px-2 py-1.5 w-40">
                      <select data-testid={`order-line-account-${i}`} value={l.account_id} onChange={(e) => setLine(i, { account_id: e.target.value })} className="w-full px-1 py-1 border border-[#E4E4E7] text-xs focus-klein">
                        <option value="">—</option>
                        {accountList.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                      </select>
                    </td>
                    <td className="px-2 py-1.5 w-16"><input data-testid={`order-line-qty-${i}`} type="number" step="0.01" value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} className="w-full px-2 py-1 border border-[#E4E4E7] text-sm text-right focus-klein num" /></td>
                    <td className="px-2 py-1.5 w-24"><input data-testid={`order-line-price-${i}`} type="number" step="0.01" value={l.unit_price} onChange={(e) => setLine(i, { unit_price: e.target.value })} className="w-full px-2 py-1 border border-[#E4E4E7] text-sm text-right focus-klein num" /></td>
                    <td className="px-2 py-1.5 w-24">
                      <select value={l.tax_rate_id || ""} onChange={(e) => setLine(i, { tax_rate_id: e.target.value || null })} className="w-full px-1 py-1 border border-[#E4E4E7] text-xs focus-klein">
                        <option value="">No tax</option>
                        {taxRates.map((t) => <option key={t.id} value={t.id}>{t.name || `${t.rate_percent}%`}</option>)}
                      </select>
                    </td>
                    <td className="px-2 py-1.5 w-8 text-right"><button onClick={() => removeLine(i)} className="p-1 text-[#E11D48] hover:bg-[#FEE2E2]"><Trash size={14} weight="bold" /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="text-right text-sm mt-2">Total: <span className="font-bold tabular">{currency} {total.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span></div>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={() => submit("draft")} disabled={saving} data-testid="order-save-draft" className="px-4 py-2 text-sm font-semibold border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] disabled:opacity-50">Save Draft</button>
          <button onClick={() => submit("sent")} disabled={saving} data-testid="order-save-send" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">{saving ? "Saving…" : "Save & Mark Sent"}</button>
        </div>
      </div>
    </div>
  );
}
