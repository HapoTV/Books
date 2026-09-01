import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar, formatApiErrorDetail } from "../api";
import { Plus, FilePdf, ArrowBendUpRight, XCircle, PencilSimple, Trash } from "@phosphor-icons/react";
import { toast } from "sonner";
import OrderEditorModal from "../components/OrderEditorModal";

const STATUS = ["all", "draft", "sent", "billed", "cancelled"];

export default function PurchaseOrders() {
  const { activeEntityId, activeEntity } = useAuth();
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState("all");
  const [editor, setEditor] = useState(null); // {order}|{}
  const [contacts, setContacts] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [taxRates, setTaxRates] = useState([]);
  const [products, setProducts] = useState([]);

  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = status !== "all" ? { status } : {};
    client.get(`/entities/${activeEntityId}/purchase-orders`, { params }).then((r) => { setOrders(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId, status]);

  useEffect(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/contacts`, { params: { type: "supplier" } }).then((r) => setContacts(r.data));
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } }).then((r) => setAccounts(r.data));
    client.get(`/entities/${activeEntityId}/tax-rates`).then((r) => setTaxRates(r.data));
    client.get(`/entities/${activeEntityId}/products`).then((r) => setProducts(r.data)).catch(() => setProducts([]));
  }, [activeEntityId]);

  const convert = async (o) => {
    if (!window.confirm(`Convert ${o.order_number} to a draft bill?`)) return;
    try { const r = await client.post(`/entities/${activeEntityId}/purchase-orders/${o.id}/convert`); toast.success(`Draft bill ${r.data.bill_number} created`); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const cancel = async (o) => {
    if (!window.confirm(`Cancel ${o.order_number}?`)) return;
    try { await client.post(`/entities/${activeEntityId}/purchase-orders/${o.id}/status`, { status: "cancelled" }); toast.success("Order cancelled"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const remove = async (o) => {
    if (!window.confirm(`Delete ${o.order_number}?`)) return;
    try { await client.delete(`/entities/${activeEntityId}/purchase-orders/${o.id}`); toast.success("Deleted"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const openPdf = (o) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/purchase-orders/${o.id}/pdf`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((b) => window.open(URL.createObjectURL(b), "_blank"));
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Purchases</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Purchase Orders</h1>
          <p className="text-[#52525B] text-sm mt-1">{orders.length} orders · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <button onClick={() => setEditor({})} data-testid="new-purchase-order" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <Plus size={16} weight="bold" /> New Purchase Order
          </button>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7] p-4 mb-4 flex items-center gap-2 flex-wrap">
        <div className="flex border border-[#E4E4E7]">
          {STATUS.map((s) => (
            <button key={s} data-testid={`po-filter-${s}`} onClick={() => setStatus(s)} className={`px-3 py-2 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 border-r border-[#E4E4E7] last:border-0 ${status === s ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>{s}</button>
          ))}
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["PO #", "Supplier", "Order date", "Delivery", "Status", "Total", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 5 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : orders.length === 0 ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No purchase orders yet.</td></tr>
            : orders.map((o) => (
              <tr key={o.id} data-testid={`po-row-${o.order_number}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] group">
                <td className="px-4 py-2.5 text-sm font-medium font-mono-plex">{o.order_number}{o.converted_number && <span className="ml-1 text-[10px] text-[#009951]">→ {o.converted_number}</span>}</td>
                <td className="px-4 py-2.5 text-sm">{o.contact_name}</td>
                <td className="px-4 py-2.5 text-sm tabular">{o.order_date}</td>
                <td className="px-4 py-2.5 text-sm tabular">{o.delivery_date || "—"}</td>
                <td className="px-4 py-2.5"><Badge status={o.status} /></td>
                <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{o.currency !== "ZAR" ? `${o.currency} ` : "R "}{o.total?.toLocaleString(undefined, { minimumFractionDigits: 2 })}</td>
                <td className="px-4 py-2.5 text-right">
                  <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                    <button onClick={() => openPdf(o)} data-testid={`po-pdf-${o.order_number}`} className="p-1.5 hover:bg-[#E4E4E7]" title="PDF"><FilePdf size={15} weight="bold" /></button>
                    {canEdit && !["billed", "cancelled"].includes(o.status) && <button onClick={() => setEditor({ order: o })} data-testid={`po-edit-${o.order_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7]" title="Edit"><PencilSimple size={15} weight="bold" /></button>}
                    {canEdit && !["billed", "cancelled"].includes(o.status) && <button onClick={() => convert(o)} data-testid={`po-convert-${o.order_number}`} className="p-1.5 hover:bg-[#DCFCE7] text-[#009951]" title="Convert to Bill"><ArrowBendUpRight size={15} weight="bold" /></button>}
                    {canEdit && !["billed", "cancelled"].includes(o.status) && <button onClick={() => cancel(o)} data-testid={`po-cancel-${o.order_number}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Cancel"><XCircle size={15} weight="bold" /></button>}
                    {canEdit && !o.converted_id && <button onClick={() => remove(o)} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Delete"><Trash size={15} weight="bold" /></button>}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {editor && (
        <OrderEditorModal type="purchase" entityId={activeEntityId} order={editor.order} contacts={contacts} accounts={accounts} taxRates={taxRates} products={products}
          onClose={() => setEditor(null)} onSaved={() => { setEditor(null); load(); }} />
      )}
    </div>
  );
}

function Badge({ status }) {
  const map = { draft: "border-[#A1A1AA] text-[#A1A1AA]", sent: "border-[#002FA7] text-[#002FA7]", billed: "border-[#009951] text-[#009951]", cancelled: "border-[#E11D48] text-[#E11D48]" };
  return <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${map[status] || map.draft}`}>{status}</span>;
}
