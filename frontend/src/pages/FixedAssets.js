import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Plus, Trash, ArrowsClockwise, Cube } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);

export default function FixedAssets() {
  const { activeEntityId, activeEntity } = useAuth();
  const [assets, setAssets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showNew, setShowNew] = useState(false);
  const canEdit = activeEntity && ["owner", "admin", "accountant"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/fixed-assets`).then((r) => { setAssets(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId]);

  const runDep = async (a) => {
    try { const { data } = await client.post(`/entities/${activeEntityId}/fixed-assets/${a.id}/run-depreciation`); toast.success(data.posted ? `Posted ${zar(data.posted)} depreciation` : "Nothing to depreciate"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const del = async (a) => {
    if (!window.confirm(`Delete ${a.name}? Posted depreciation entries are kept.`)) return;
    try { await client.delete(`/entities/${activeEntityId}/fixed-assets/${a.id}`); toast.success("Asset removed"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Assets</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Fixed Asset Register</h1>
          <p className="text-[#52525B] text-sm mt-1">{assets.length} assets · straight-line, auto-depreciated monthly · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <button onClick={() => setShowNew(true)} data-testid="new-asset-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <Plus size={16} weight="bold" /> Add Asset
          </button>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Asset", "Account", "Cost", "Monthly", "Accumulated", "Book Value", "Next Run", "Status", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 2 && i <= 5 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={9} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : assets.length === 0 ? <tr><td colSpan={9} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No fixed assets yet. Add one to book depreciation automatically.</td></tr>
            : assets.map((a) => (
              <tr key={a.id} data-testid={`asset-row-${a.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                <td className="px-4 py-2.5 text-sm font-medium">{a.name}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{a.asset_account_name}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(a.cost)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(a.monthly_amount)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(a.accumulated_depreciation)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(a.book_value)}</td>
                <td className="px-4 py-2.5 text-sm tabular">{a.status === "active" ? a.next_depreciation_date : "—"}</td>
                <td className="px-4 py-2.5"><span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${a.status === "active" ? "border-[#009951] text-[#009951]" : "border-[#A1A1AA] text-[#A1A1AA]"}`}>{a.status === "fully_depreciated" ? "Fully dep." : a.status}</span></td>
                <td className="px-4 py-2.5 text-right">
                  {canEdit && (
                    <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                      {a.status === "active" && <button onClick={() => runDep(a)} data-testid={`run-dep-${a.id}`} className="p-1.5 hover:bg-[#DCFCE7] text-[#009951]" title="Post next month's depreciation"><ArrowsClockwise size={15} weight="bold" /></button>}
                      <button onClick={() => del(a)} data-testid={`delete-asset-${a.id}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Delete"><Trash size={15} weight="bold" /></button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showNew && <NewAssetModal entityId={activeEntityId} onClose={() => setShowNew(false)} onDone={() => { setShowNew(false); load(); }} />}
    </div>
  );
}

function NewAssetModal({ entityId, onClose, onDone }) {
  const [accounts, setAccounts] = useState([]);
  const [name, setName] = useState("");
  const [accountId, setAccountId] = useState("");
  const [cost, setCost] = useState("");
  const [life, setLife] = useState(60);
  const [salvage, setSalvage] = useState("0");
  const [startDate, setStartDate] = useState(today());
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    client.get(`/entities/${entityId}/accounts`, { params: { include_inactive: false } })
      .then((r) => setAccounts(r.data.filter((a) => a.account_subtype === "fixed_asset")));
  }, [entityId]);

  const c = parseFloat(cost) || 0, s = parseFloat(salvage) || 0, m = parseInt(life) || 0;
  const monthly = m > 0 ? (c - s) / m : 0;

  const save = async () => {
    if (!name.trim()) return toast.error("Enter an asset name");
    if (!accountId) return toast.error("Pick a fixed-asset account");
    if (c <= 0 || m <= 0) return toast.error("Cost and useful life must be greater than zero");
    setSaving(true);
    try {
      await client.post(`/entities/${entityId}/fixed-assets`, {
        name: name.trim(), asset_account_id: accountId, cost: c, useful_life_months: m,
        depreciation_start_date: startDate, salvage_value: s,
      });
      toast.success("Asset added"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-lg fade-up" onClick={(e) => e.stopPropagation()} data-testid="new-asset-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight flex items-center gap-2"><Cube size={18} weight="bold" /> New Fixed Asset</h3><p className="text-xs text-[#52525B] mt-1">Straight-line depreciation posts monthly: Dr 6700 Depreciation / Cr 1590 Accumulated Depreciation.</p></div>
        <div className="p-6 space-y-4">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Asset name</label><input data-testid="asset-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Delivery Vehicle" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Asset account</label>
            <select data-testid="asset-account" value={accountId} onChange={(e) => setAccountId(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
              <option value="">Select fixed-asset account…</option>
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
            </select>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Cost (R)</label><input data-testid="asset-cost" type="number" step="0.01" min="0" value={cost} onChange={(e) => setCost(e.target.value)} placeholder="0.00" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Life (months)</label><input data-testid="asset-life" type="number" min="1" value={life} onChange={(e) => setLife(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Salvage (R)</label><input data-testid="asset-salvage" type="number" step="0.01" min="0" value={salvage} onChange={(e) => setSalvage(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein num" /></div>
          </div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Depreciation start date</label><input data-testid="asset-start" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div className="bg-[#F8F9FA] border border-[#E4E4E7] px-4 py-3 flex items-center justify-between text-sm">
            <span className="text-[#52525B]">Monthly depreciation</span>
            <span className="font-chivo font-bold tabular" data-testid="asset-monthly-preview">{zar(monthly)}</span>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={save} disabled={saving} data-testid="save-asset-button" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">Add Asset</button>
        </div>
      </div>
    </div>
  );
}
