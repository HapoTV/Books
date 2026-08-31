import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { CheckCircle, Warning, FilePdf, FileXls } from "@phosphor-icons/react";

const TYPE_COLOR = { asset: "#002FA7", liability: "#52525B", equity: "#A1A1AA", revenue: "#009951", expense: "#E11D48" };

export default function TrialBalance() {
  const { activeEntityId, activeEntity } = useAuth();
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/reports/trial-balance`, { params: { as_of: asOf } })
      .then((r) => { setData(r.data); setLoading(false); });
  }, [activeEntityId, asOf]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/reports/trial-balance/export?format=${format}&as_of=${asOf}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `trial_balance.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Trial Balance</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name} · posted entries only</p>
        </div>
        <div className="flex items-end gap-2">
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">As of date</label>
            <input type="date" data-testid="trial-balance-date" value={asOf} onChange={(e) => setAsOf(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" />
          </div>
          <button onClick={() => exportFile("pdf")} data-testid="export-tb-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-tb-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      {data && (
        <div className={`mb-4 flex items-center gap-2 px-4 py-3 border ${data.balanced ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#009951]" : "bg-[#FEF2F2] border-[#FECACA] text-[#E11D48]"}`} data-testid="tb-balance-indicator">
          {data.balanced ? <CheckCircle size={20} weight="fill" /> : <Warning size={20} weight="fill" />}
          <span className="text-sm font-semibold">{data.balanced ? "Books are balanced — total debits equal total credits." : "Out of balance — debits do not equal credits."}</span>
        </div>
      )}

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left">Code</th>
              <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left">Account</th>
              <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right">Debit</th>
              <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right">Credit</th>
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={4} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : !data || data.rows.length === 0 ? <tr><td colSpan={4} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No posted transactions as of this date.</td></tr>
            : data.rows.map((r) => (
              <tr key={r.code} data-testid={`tb-row-${r.code}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                <td className="px-4 py-2.5 text-sm font-mono-plex tabular"><span className="inline-block w-2 h-2 mr-2" style={{ background: TYPE_COLOR[r.account_type] }} />{r.code}</td>
                <td className="px-4 py-2.5 text-sm">{r.name}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{r.debit ? zar(r.debit) : ""}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{r.credit ? zar(r.credit) : ""}</td>
              </tr>
            ))}
          </tbody>
          {data && data.rows.length > 0 && (
            <tfoot>
              <tr className="border-t-2 border-[#002FA7] font-chivo font-bold">
                <td className="px-4 py-3 text-sm" colSpan={2}>TOTAL</td>
                <td className="px-4 py-3 text-sm text-right tabular text-[#002FA7]" data-testid="tb-total-debit">{zar(data.total_debit)}</td>
                <td className="px-4 py-3 text-sm text-right tabular text-[#002FA7]" data-testid="tb-total-credit">{zar(data.total_credit)}</td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  );
}
