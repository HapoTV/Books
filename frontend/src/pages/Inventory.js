import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Plus, Trash, Package, PencilSimple, ClockCounterClockwise, Sliders } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);

export default function Inventory() {
  const { activeEntityId, activeEntity } = useAuth();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [modal, setModal] = useState(null); // {mode:'new'|'edit'|'receive', item}
  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/inventory`).then((r) => { setItems(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId]);

  const del = async (it) => {
    if (!window.confirm(`Delete ${it.name}? Posted stock journals are kept.`)) return;
    try { await client.delete(`/entities/${activeEntityId}/inventory/${it.id}`); toast.success("Item removed"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  const totalValue = items.reduce((s, i) => s + (i.stock_value || 0), 0);

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Assets</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Inventory</h1>
          <p className="text-[#52525B] text-sm mt-1">{items.length} items · stock value {zar(totalValue)} · weighted-average cost · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <button onClick={() => setModal({ mode: "new" })} data-testid="new-item-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <Plus size={16} weight="bold" /> New Item
          </button>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Item", "SKU", "On Hand", "Unit Cost", "Sales Price", "Stock Value", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 2 && i <= 5 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : items.length === 0 ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No stock items yet. Add one, then link it on invoice lines to auto-post COGS.</td></tr>
            : items.map((it) => (
              <tr key={it.id} data-testid={`item-row-${it.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                <td className="px-4 py-2.5 text-sm font-medium">{it.name}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B] font-mono-plex">{it.sku || "—"}</td>
                <td className={`px-4 py-2.5 text-sm text-right tabular ${it.quantity_on_hand < 0 ? "text-[#E11D48] font-semibold" : ""}`}>
                  <span className="inline-flex items-center gap-1.5 justify-end">
                    {it.low_stock && <span data-testid={`low-badge-${it.id}`} className="text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 border border-[#D97706] text-[#D97706]">Low</span>}
                    {it.quantity_on_hand}
                  </span>
                </td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(it.unit_cost)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(it.sales_price)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(it.stock_value)}</td>
                <td className="px-4 py-2.5 text-right">
                  {canEdit && (
                    <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                      <button onClick={() => setModal({ mode: "history", item: it })} data-testid={`history-item-${it.id}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#52525B]" title="Stock history"><ClockCounterClockwise size={15} weight="bold" /></button>
                      <button onClick={() => setModal({ mode: "receive", item: it })} data-testid={`receive-item-${it.id}`} className="p-1.5 hover:bg-[#DCFCE7] text-[#009951]" title="Receive stock"><Package size={15} weight="bold" /></button>
                      <button onClick={() => setModal({ mode: "adjust", item: it })} data-testid={`adjust-item-${it.id}`} className="p-1.5 hover:bg-[#FEF3C7] text-[#D97706]" title="Stock adjustment / write-off"><Sliders size={15} weight="bold" /></button>
                      <button onClick={() => setModal({ mode: "edit", item: it })} data-testid={`edit-item-${it.id}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7]" title="Edit"><PencilSimple size={15} weight="bold" /></button>
                      <button onClick={() => del(it)} data-testid={`delete-item-${it.id}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Delete"><Trash size={15} weight="bold" /></button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {modal && (modal.mode === "receive"
        ? <ReceiveModal entityId={activeEntityId} item={modal.item} onClose={() => setModal(null)} onDone={() => { setModal(null); load(); }} />
        : modal.mode === "adjust"
        ? <AdjustModal entityId={activeEntityId} item={modal.item} onClose={() => setModal(null)} onDone={() => { setModal(null); load(); }} />
        : modal.mode === "history"
        ? <MovementsModal entityId={activeEntityId} item={modal.item} onClose={() => setModal(null)} />
        : <ItemModal entityId={activeEntityId} item={modal.item} onClose={() => setModal(null)} onDone={() => { setModal(null); load(); }} />)}
    </div>
  );
}

function MovementsModal({ entityId, item, onClose }) {
  const [moves, setMoves] = useState([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    client.get(`/entities/${entityId}/inventory/${item.id}/movements`).then((r) => { setMoves(r.data); setLoading(false); }).catch(() => setLoading(false));
  }, [entityId, item.id]);
  const TYPE = { opening: "border-[#A1A1AA] text-[#A1A1AA]", receipt: "border-[#009951] text-[#009951]", sale: "border-[#002FA7] text-[#002FA7]", void_restock: "border-[#7C3AED] text-[#7C3AED]", adjustment: "border-[#D97706] text-[#D97706]" };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-2xl fade-up max-h-[90vh] overflow-auto" onClick={(e) => e.stopPropagation()} data-testid="movements-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Stock History — {item.name}</h3><p className="text-xs text-[#52525B] mt-1">Every receipt and sale, with running balance.</p></div>
        <div className="p-6">
          <table className="w-full">
            <thead><tr className="border-b border-[#E4E4E7]">{["Date", "Type", "Qty", "Unit Cost", "Balance", "Reference"].map((h, i) => <th key={i} className={`px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 2 && i <= 4 ? "text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
            <tbody>
              {loading ? <tr><td colSpan={6} className="px-3 py-8 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
              : moves.length === 0 ? <tr><td colSpan={6} className="px-3 py-8 text-center text-sm text-[#A1A1AA]">No movements yet.</td></tr>
              : moves.map((m) => (
                <tr key={m.id} data-testid={`movement-row-${m.id}`} className="border-b border-[#F4F4F5]">
                  <td className="px-3 py-2 text-sm tabular">{m.date}</td>
                  <td className="px-3 py-2"><span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${TYPE[m.type] || TYPE.opening}`}>{m.type}</span></td>
                  <td className={`px-3 py-2 text-sm text-right tabular ${m.quantity < 0 ? "text-[#E11D48]" : "text-[#009951]"}`}>{m.quantity > 0 ? "+" : ""}{m.quantity}</td>
                  <td className="px-3 py-2 text-sm text-right tabular">{zar(m.unit_cost)}</td>
                  <td className="px-3 py-2 text-sm text-right tabular font-medium">{m.balance_after}</td>
                  <td className="px-3 py-2 text-sm text-[#52525B] font-mono-plex">{m.reference || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end"><button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Close</button></div>
      </div>
    </div>
  );
}

function ItemModal({ entityId, item, onClose, onDone }) {
  const isEdit = !!item;
  const [name, setName] = useState(item?.name || "");
  const [sku, setSku] = useState(item?.sku || "");
  const [unitCost, setUnitCost] = useState(item?.unit_cost ?? "");
  const [salesPrice, setSalesPrice] = useState(item?.sales_price ?? "");
  const [openingQty, setOpeningQty] = useState("0");
  const [reorder, setReorder] = useState(item?.reorder_level ?? "0");
  const [saving, setSaving] = useState(false);

  const save = async () => {
    if (!name.trim()) return toast.error("Enter an item name");
    setSaving(true);
    try {
      const body = { name: name.trim(), sku, unit_cost: parseFloat(unitCost) || 0, sales_price: parseFloat(salesPrice) || 0, opening_quantity: parseFloat(openingQty) || 0, reorder_level: parseFloat(reorder) || 0 };
      if (isEdit) await client.put(`/entities/${entityId}/inventory/${item.id}`, body);
      else await client.post(`/entities/${entityId}/inventory`, body);
      toast.success(isEdit ? "Item updated" : "Item added"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="item-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">{isEdit ? "Edit Item" : "New Stock Item"}</h3></div>
        <div className="p-6 space-y-4">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Name</label><input data-testid="item-name" value={name} onChange={(e) => setName(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">SKU</label><input data-testid="item-sku" value={sku} onChange={(e) => setSku(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div className="grid grid-cols-2 gap-3">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Unit cost (R)</label><input data-testid="item-cost" type="number" step="0.01" min="0" value={unitCost} onChange={(e) => setUnitCost(e.target.value)} disabled={isEdit} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num disabled:bg-[#F4F4F5]" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Sales price (R)</label><input data-testid="item-price" type="number" step="0.01" min="0" value={salesPrice} onChange={(e) => setSalesPrice(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
          </div>
          {!isEdit && <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Opening quantity</label><input data-testid="item-opening" type="number" step="1" min="0" value={openingQty} onChange={(e) => setOpeningQty(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /><p className="text-[11px] text-[#A1A1AA] mt-1">Opening stock posts Dr 1200 Inventory / Cr 3300 Shareholder Contributions.</p></div>}
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Reorder level (low-stock alert)</label><input data-testid="item-reorder" type="number" step="1" min="0" value={reorder} onChange={(e) => setReorder(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /><p className="text-[11px] text-[#A1A1AA] mt-1">Flagged on the dashboard when on-hand drops to or below this. 0 = no alert.</p></div>
          {isEdit && <p className="text-[11px] text-[#A1A1AA]">Unit cost changes only via "Receive stock" (weighted-average).</p>}
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={save} disabled={saving} data-testid="save-item-button" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">{isEdit ? "Save" : "Add Item"}</button>
        </div>
      </div>
    </div>
  );
}

function ReceiveModal({ entityId, item, onClose, onDone }) {
  const [qty, setQty] = useState("");
  const [cost, setCost] = useState(item.unit_cost || "");
  const [date, setDate] = useState(today());
  const [source, setSource] = useState("payable");
  const [saving, setSaving] = useState(false);

  const q = parseFloat(qty) || 0, c = parseFloat(cost) || 0;
  const newQty = (item.quantity_on_hand || 0) + q;
  const newAvg = newQty > 0 ? (((item.quantity_on_hand || 0) * (item.unit_cost || 0)) + q * c) / newQty : c;

  const save = async () => {
    if (q <= 0) return toast.error("Enter a quantity greater than zero");
    setSaving(true);
    try {
      await client.post(`/entities/${entityId}/inventory/${item.id}/receive`, { quantity: q, unit_cost: c, date, source });
      toast.success("Stock received"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="receive-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Receive Stock — {item.name}</h3><p className="text-xs text-[#52525B] mt-1">On hand {item.quantity_on_hand} @ avg {zar(item.unit_cost)}</p></div>
        <div className="p-6 space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Quantity</label><input data-testid="receive-qty" type="number" step="1" min="0" value={qty} onChange={(e) => setQty(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Unit cost (R)</label><input data-testid="receive-cost" type="number" step="0.01" min="0" value={cost} onChange={(e) => setCost(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Date</label><input data-testid="receive-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Offset</label>
              <select data-testid="receive-source" value={source} onChange={(e) => setSource(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="payable">Accounts Payable (2000)</option>
                <option value="opening">Opening / Contribution (3300)</option>
              </select>
            </div>
          </div>
          <div className="bg-[#F8F9FA] border border-[#E4E4E7] px-4 py-3 flex items-center justify-between text-sm">
            <span className="text-[#52525B]">New on hand / avg cost</span>
            <span className="font-chivo font-bold tabular" data-testid="receive-preview">{newQty} @ {zar(newAvg)}</span>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={save} disabled={saving} data-testid="receive-submit" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">Receive</button>
        </div>
      </div>
    </div>
  );
}

function AdjustModal({ entityId, item, onClose, onDone }) {
  const [direction, setDirection] = useState("out"); // out = write-off, in = increase
  const [qty, setQty] = useState("");
  const [date, setDate] = useState(today());
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);

  const absQty = Math.abs(parseFloat(qty) || 0);
  const signed = direction === "out" ? -absQty : absQty;
  const newQty = (item.quantity_on_hand || 0) + signed;
  const value = absQty * (item.unit_cost || 0);

  const save = async () => {
    if (absQty <= 0) return toast.error("Enter a quantity greater than zero");
    if (!reason.trim()) return toast.error("Enter a reason");
    setSaving(true);
    try {
      await client.post(`/entities/${entityId}/inventory/${item.id}/adjust`, { quantity: signed, date, reason: reason.trim() });
      toast.success("Stock adjusted"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="adjust-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Stock Adjustment — {item.name}</h3><p className="text-xs text-[#52525B] mt-1">On hand {item.quantity_on_hand} @ avg {zar(item.unit_cost)}</p></div>
        <div className="p-6 space-y-4">
          <div className="flex border border-[#E4E4E7]">
            <button data-testid="adjust-dir-out" onClick={() => setDirection("out")} className={`flex-1 px-3 py-2 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 ${direction === "out" ? "bg-[#E11D48] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>Write off / Loss</button>
            <button data-testid="adjust-dir-in" onClick={() => setDirection("in")} className={`flex-1 px-3 py-2 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 ${direction === "in" ? "bg-[#009951] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>Increase / Found</button>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Quantity</label><input data-testid="adjust-qty" type="number" step="1" min="0" value={qty} onChange={(e) => setQty(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Date</label><input data-testid="adjust-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          </div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Reason</label><input data-testid="adjust-reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Damaged in storage" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div className="bg-[#F8F9FA] border border-[#E4E4E7] px-4 py-3 flex items-center justify-between text-sm">
            <span className="text-[#52525B]">New on hand · GL value</span>
            <span className="font-chivo font-bold tabular" data-testid="adjust-preview">{newQty} · {zar(value)}</span>
          </div>
          <p className="text-[11px] text-[#A1A1AA]">{direction === "out" ? "Posts Dr 5000 COGS / Cr 1200 Inventory." : "Posts Dr 1200 Inventory / Cr 5000 COGS."}</p>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={save} disabled={saving} data-testid="adjust-submit" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">Post Adjustment</button>
        </div>
      </div>
    </div>
  );
}

