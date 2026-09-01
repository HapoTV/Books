import React, { useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { formatApiErrorDetail } from "../api";
import { Warning, Trash } from "@phosphor-icons/react";
import { toast } from "sonner";

const CATEGORIES = [
  { key: "sales", label: "Sales", desc: "Invoices, quotes & sales orders" },
  { key: "purchases", label: "Purchases", desc: "Bills & purchase orders" },
  { key: "bank_reconciliation", label: "Bank reconciliation", desc: "Imported bank transactions + entries created from them" },
  { key: "opening_balances", label: "Opening balances", desc: "Prior-year opening balance entry" },
  { key: "journal_entries", label: "Journal entries", desc: "Manual & auto journals (keeps opening balances unless also selected)" },
  { key: "inventory", label: "Inventory", desc: "Inventory items & stock movements" },
  { key: "fixed_assets", label: "Fixed assets", desc: "Assets & depreciation schedules" },
  { key: "projects", label: "Projects", desc: "Projects, time entries & costs" },
  { key: "recurring", label: "Recurring", desc: "Recurring invoice & bill templates" },
  { key: "audit", label: "Audit trail", desc: "Audit log records" },
];

export default function ResetData() {
  const { activeEntityId, activeEntity } = useAuth();
  const [selected, setSelected] = useState([]);
  const [confirmName, setConfirmName] = useState("");
  const [saving, setSaving] = useState(false);

  const isAdmin = activeEntity && ["owner", "admin"].includes(activeEntity.role);
  const toggle = (k) => setSelected((s) => (s.includes(k) ? s.filter((x) => x !== k) : [...s, k]));
  const allKeys = CATEGORIES.map((c) => c.key);
  const allSelected = selected.length === allKeys.length;
  const toggleAll = () => setSelected(allSelected ? [] : allKeys);

  const run = async () => {
    if (selected.length === 0) return toast.error("Select at least one category to wipe");
    if (confirmName !== activeEntity?.name) return toast.error("Type the exact company name to confirm");
    if (!window.confirm(`This permanently deletes the selected data for ${activeEntity.name}. Continue?`)) return;
    setSaving(true);
    try {
      const { data } = await client.post(`/entities/${activeEntityId}/reset-data`, { categories: selected, confirm_name: confirmName });
      const summary = Object.entries(data.deleted).map(([k, v]) => `${v} ${k}`).join(", ") || "nothing";
      toast.success(`Reset complete — removed ${summary}`);
      setSelected([]); setConfirmName("");
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  if (!isAdmin) return <div className="p-8 text-sm text-[#A1A1AA]">Only owners and admins can reset company data.</div>;

  return (
    <div className="p-8 max-w-3xl">
      <div className="mb-6">
        <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Danger Zone</div>
        <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Reset Company Data</h1>
        <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name} · wipe dummy / test data so you can start fresh</p>
      </div>

      <div className="bg-[#FEF2F2] border border-[#FCA5A5] p-4 mb-6 flex items-start gap-3">
        <Warning size={20} weight="fill" className="text-[#E11D48] shrink-0 mt-0.5" />
        <div className="text-sm text-[#991B1B]">
          This permanently deletes the selected transactional data for <b>{activeEntity?.name}</b> only. Your chart of accounts, tax rates, contacts, products and company settings are kept. This cannot be undone.
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7] divide-y divide-[#F4F4F5]">
        <label data-testid="reset-select-all" className="flex items-center gap-3 p-4 cursor-pointer bg-[#FAFAFA] hover:bg-[#F4F4F5] font-semibold">
          <input type="checkbox" checked={allSelected} onChange={toggleAll} className="mt-0.5" />
          <span className="text-sm">Wipe everything (select all) — keep only chart of accounts, tax rates, contacts, products &amp; settings</span>
        </label>
        {CATEGORIES.map((c) => (
          <label key={c.key} data-testid={`reset-cat-${c.key}`} className="flex items-start gap-3 p-4 cursor-pointer hover:bg-[#F8F9FA]">
            <input type="checkbox" checked={selected.includes(c.key)} onChange={() => toggle(c.key)} className="mt-1" />
            <div><div className="text-sm font-semibold">{c.label}</div><div className="text-xs text-[#52525B]">{c.desc}</div></div>
          </label>
        ))}
      </div>

      <div className="mt-6">
        <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Type "{activeEntity?.name}" to confirm</label>
        <input data-testid="reset-confirm-name" value={confirmName} onChange={(e) => setConfirmName(e.target.value)} placeholder={activeEntity?.name} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
      </div>

      <button onClick={run} disabled={saving || selected.length === 0 || confirmName !== activeEntity?.name} data-testid="reset-run" className="mt-4 flex items-center gap-1.5 text-sm font-semibold px-5 py-2.5 bg-[#E11D48] hover:bg-[#BE123C] text-white disabled:opacity-40">
        <Trash size={16} weight="bold" /> {saving ? "Wiping…" : "Permanently Delete Selected Data"}
      </button>
    </div>
  );
}
