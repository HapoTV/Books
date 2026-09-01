import React, { useEffect, useState, useMemo } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Plus, PencilSimple, Trash, MagnifyingGlass, Package, Wrench } from "@phosphor-icons/react";
import { toast } from "sonner";

const EMPTY = {
  name: "", code: "", description: "", type: "service", sales_price: "",
  sales_account_id: "", tax_rate_id: "", purchase_price: "", purchase_account_id: "",
  inventory_item_id: "", is_active: true,
};

export default function Products() {
  const { activeEntityId, activeEntity } = useAuth();
  const [products, setProducts] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [taxRates, setTaxRates] = useState([]);
  const [inventory, setInventory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [modal, setModal] = useState(null);

  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/products`).then((r) => { setProducts(r.data); setLoading(false); });
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } }).then((r) => setAccounts(r.data));
    client.get(`/entities/${activeEntityId}/tax-rates`).then((r) => setTaxRates(r.data));
    client.get(`/entities/${activeEntityId}/inventory`).then((r) => setInventory(r.data)).catch(() => {});
  };
  useEffect(load, [activeEntityId]);

  const filtered = useMemo(() => products.filter((p) => {
    const s = search.toLowerCase();
    return !s || p.name.toLowerCase().includes(s) || (p.code || "").toLowerCase().includes(s);
  }), [products, search]);

  const save = async (form) => {
    const body = {
      ...form,
      sales_price: parseFloat(form.sales_price) || 0,
      purchase_price: parseFloat(form.purchase_price) || 0,
      sales_account_id: form.sales_account_id || null,
      purchase_account_id: form.purchase_account_id || null,
      tax_rate_id: form.tax_rate_id || null,
      inventory_item_id: form.inventory_item_id || null,
    };
    try {
      if (modal.mode === "edit") await client.put(`/entities/${activeEntityId}/products/${modal.data.id}`, body);
      else await client.post(`/entities/${activeEntityId}/products`, body);
      toast.success(modal.mode === "edit" ? "Item updated" : "Item created");
      setModal(null); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  const remove = async (p) => {
    if (!window.confirm(`Delete "${p.name}"?`)) return;
    try { await client.delete(`/entities/${activeEntityId}/products/${p.id}`); toast.success("Item deleted"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Sales</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Products & Services</h1>
          <p className="text-[#52525B] text-sm mt-1">{products.length} items · reusable lines for quotes & invoices · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <button onClick={() => setModal({ mode: "create", data: EMPTY })} data-testid="add-product-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <Plus size={16} weight="bold" /> Add Item
          </button>
        )}
      </div>

      <div className="relative flex-1 min-w-[220px] max-w-sm mb-4">
        <MagnifyingGlass size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#A1A1AA]" />
        <input data-testid="product-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name or code…" className="w-full pl-9 pr-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" />
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Code", "Name", "Type", "Sales Account", "Sales Price", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 4 ? "text-right" : i === 5 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : filtered.length === 0 ? <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No items yet. Add products or services to reuse on quotes and invoices.</td></tr>
            : filtered.map((p) => (
              <tr key={p.id} data-testid={`product-row-${p.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                <td className="px-4 py-2.5 text-sm font-mono-plex text-[#52525B]">{p.code || "—"}</td>
                <td className="px-4 py-2.5 text-sm font-medium flex items-center gap-2">
                  {p.type === "product" ? <Package size={16} className="text-[#A1A1AA]" weight="fill" /> : <Wrench size={16} className="text-[#A1A1AA]" weight="fill" />}
                  {p.name}
                </td>
                <td className="px-4 py-2.5"><span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border border-[#E4E4E7] text-[#52525B] capitalize">{p.type}</span></td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{p.sales_account_name || "—"}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(p.sales_price)}</td>
                <td className="px-4 py-2.5 text-right">
                  {canEdit && (
                    <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                      <button onClick={() => setModal({ mode: "edit", data: { ...EMPTY, ...p } })} data-testid={`edit-product-${p.id}`} className="p-1.5 hover:bg-[#E4E4E7]"><PencilSimple size={15} weight="bold" /></button>
                      <button onClick={() => remove(p)} data-testid={`delete-product-${p.id}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]"><Trash size={15} weight="bold" /></button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {modal && <ProductModal modal={modal} accounts={accounts} taxRates={taxRates} inventory={inventory} onClose={() => setModal(null)} onSave={save} />}
    </div>
  );
}

function ProductModal({ modal, accounts, taxRates, inventory, onClose, onSave }) {
  const [form, setForm] = useState(modal.data);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const revenue = accounts.filter((a) => a.account_type === "revenue");
  const expense = accounts.filter((a) => ["expense"].includes(a.account_type));
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-lg fade-up max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()} data-testid="product-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">{modal.mode === "edit" ? "Edit Item" : "New Item"}</h3></div>
        <div className="p-6 space-y-4">
          <div className="grid grid-cols-3 gap-3">
            <Field label="Code"><input data-testid="product-code-input" value={form.code} onChange={(e) => set("code", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein font-mono-plex" /></Field>
            <div className="col-span-2"><Field label="Name"><input data-testid="product-name-input" value={form.name} onChange={(e) => set("name", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field></div>
          </div>
          <Field label="Description"><textarea data-testid="product-description-input" value={form.description} onChange={(e) => set("description", e.target.value)} rows={2} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Type">
              <select data-testid="product-type-select" value={form.type} onChange={(e) => set("type", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein capitalize">
                {["service", "product"].map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
            <Field label="Sales Price"><input data-testid="product-price-input" type="number" step="0.01" value={form.sales_price} onChange={(e) => set("sales_price", e.target.value)} placeholder="0.00" className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Sales Account">
              <select data-testid="product-sales-account" value={form.sales_account_id || ""} onChange={(e) => set("sales_account_id", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="">— none —</option>
                {revenue.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
              </select>
            </Field>
            <Field label="Tax Rate">
              <select data-testid="product-tax-rate" value={form.tax_rate_id || ""} onChange={(e) => set("tax_rate_id", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="">No tax</option>
                {taxRates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Purchase Price"><input data-testid="product-purchase-price" type="number" step="0.01" value={form.purchase_price} onChange={(e) => set("purchase_price", e.target.value)} placeholder="0.00" className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
            <Field label="Purchase Account">
              <select data-testid="product-purchase-account" value={form.purchase_account_id || ""} onChange={(e) => set("purchase_account_id", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="">— none —</option>
                {expense.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
              </select>
            </Field>
          </div>
          {form.type === "product" && (
            <Field label="Link to Stock Item (optional — enables COGS on sale)">
              <select data-testid="product-inventory-link" value={form.inventory_item_id || ""} onChange={(e) => set("inventory_item_id", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                <option value="">— not tracked —</option>
                {inventory.map((it) => <option key={it.id} value={it.id}>{it.name}{it.sku ? ` (${it.sku})` : ""}</option>)}
              </select>
            </Field>
          )}
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA] transition-colors duration-150">Cancel</button>
          <button onClick={() => onSave(form)} disabled={!form.name} data-testid="product-save" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150 disabled:opacity-50">Save</button>
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }) {
  return <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{label}</label><div className="mt-1">{children}</div></div>;
}
