import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { FloppyDisk, TrendUp, TrendDown } from "@phosphor-icons/react";
import { toast } from "sonner";

export default function Budget() {
  const { activeEntityId, activeEntity } = useAuth();
  const [month, setMonth] = useState(new Date().toISOString().slice(0, 7));
  const [accounts, setAccounts] = useState([]);
  const [budgets, setBudgets] = useState({});
  const [actuals, setActuals] = useState({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const canEdit = activeEntity && ["owner", "admin", "accountant"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    Promise.all([
      client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } }),
      client.get(`/entities/${activeEntityId}/budgets`, { params: { month } }),
      client.get(`/entities/${activeEntityId}/reports/budget-variance`, { params: { month } }),
    ]).then(([a, b, v]) => {
      setAccounts(a.data.filter((x) => x.account_type === "revenue" || x.account_type === "expense"));
      setBudgets(b.data || {});
      const act = {}; (v.data.rows || []).forEach((r) => { act[r.account_id] = r.actual; });
      setActuals(act); setLoading(false);
    });
  };
  useEffect(load, [activeEntityId, month]);

  const setAmt = (id, val) => setBudgets((b) => ({ ...b, [id]: val }));

  const save = async () => {
    setSaving(true);
    try {
      const rows = accounts.map((a) => ({ account_id: a.id, amount: parseFloat(budgets[a.id]) || 0 }));
      await client.put(`/entities/${activeEntityId}/budgets`, { month, rows });
      toast.success("Budget saved"); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  const revenue = accounts.filter((a) => a.account_type === "revenue");
  const expense = accounts.filter((a) => a.account_type === "expense");

  return (
    <div className="p-8 pb-24">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Budget vs Actual</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name} · set monthly budgets and track variance</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">Month</label><input type="month" data-testid="budget-month" value={month} onChange={(e) => setMonth(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          {canEdit && <button onClick={save} disabled={saving} data-testid="save-budget-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50"><FloppyDisk size={16} weight="bold" /> Save Budget</button>}
        </div>
      </div>

      {loading ? <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#A1A1AA]">Loading…</div> : (
        <div className="space-y-4">
          <BudgetTable title="Revenue" icon={TrendUp} rows={revenue} budgets={budgets} actuals={actuals} setAmt={setAmt} canEdit={canEdit} />
          <BudgetTable title="Expenses" icon={TrendDown} rows={expense} budgets={budgets} actuals={actuals} setAmt={setAmt} canEdit={canEdit} />
        </div>
      )}
    </div>
  );
}

function BudgetTable({ title, icon: Icon, rows, budgets, actuals, setAmt, canEdit }) {
  const tB = rows.reduce((s, a) => s + (parseFloat(budgets[a.id]) || 0), 0);
  const tA = rows.reduce((s, a) => s + (actuals[a.id] || 0), 0);
  return (
    <div className="bg-white border border-[#E4E4E7]" data-testid={`budget-${title.toLowerCase()}`}>
      <div className="px-6 py-3 border-b border-[#E4E4E7] flex items-center gap-2"><Icon size={16} weight="bold" /><span className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{title}</span></div>
      <table className="w-full">
        <thead><tr className="border-b border-[#F4F4F5]">{["Account", "Budget", "Actual", "Variance"].map((h, i) => <th key={i} className={`px-6 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 0 ? "text-left" : "text-right"}`}>{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((a) => {
            const b = parseFloat(budgets[a.id]) || 0, act = actuals[a.id] || 0, v = act - b;
            return (
              <tr key={a.id} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA]">
                <td className="px-6 py-2 text-sm"><span className="font-mono-plex text-[#A1A1AA] mr-2">{a.code}</span>{a.name}</td>
                <td className="px-6 py-1.5 text-right">
                  {canEdit
                    ? <input data-testid={`budget-input-${a.code}`} type="number" step="0.01" value={budgets[a.id] ?? ""} onChange={(e) => setAmt(a.id, e.target.value)} placeholder="0.00" className="w-32 px-2 py-1 bg-white border border-[#E4E4E7] text-sm text-right focus-klein num" />
                    : <span className="text-sm tabular">{zar(b)}</span>}
                </td>
                <td className="px-6 py-2 text-sm text-right tabular">{zar(act)}</td>
                <td className={`px-6 py-2 text-sm text-right tabular font-medium ${v >= 0 ? "text-[#009951]" : "text-[#E11D48]"}`}>{v >= 0 ? "+" : ""}{zar(v)}</td>
              </tr>
            );
          })}
          <tr className="border-t border-[#E4E4E7] font-semibold bg-[#F8F9FA]">
            <td className="px-6 py-2.5 text-sm">Total {title}</td>
            <td className="px-6 py-2.5 text-sm text-right tabular">{zar(tB)}</td>
            <td className="px-6 py-2.5 text-sm text-right tabular">{zar(tA)}</td>
            <td className={`px-6 py-2.5 text-sm text-right tabular ${tA - tB >= 0 ? "text-[#009951]" : "text-[#E11D48]"}`}>{tA - tB >= 0 ? "+" : ""}{zar(tA - tB)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
