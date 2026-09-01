import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { FilePdf, FileXls, CheckCircle, Warning } from "@phosphor-icons/react";

export default function BalanceSheet() {
  const { activeEntityId, activeEntity } = useAuth();
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/reports/balance-sheet`, { params: { as_of: asOf } })
      .then((r) => { setData(r.data); setLoading(false); });
  }, [activeEntityId, asOf]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/reports/balance-sheet/export?format=${format}&as_of=${asOf}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `balance_sheet.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  const comp = data?.has_prior;

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Balance Sheet</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name}{comp ? " · with prior-year comparison" : ""}</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">As of date</label><input type="date" data-testid="bs-date" value={asOf} onChange={(e) => setAsOf(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <button onClick={() => exportFile("pdf")} data-testid="export-bs-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-bs-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      {data && (
        <div className={`mb-4 flex items-center gap-2 px-4 py-3 border ${data.balanced ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#009951]" : "bg-[#FEF2F2] border-[#FECACA] text-[#E11D48]"}`} data-testid="bs-balance-indicator">
          {data.balanced ? <CheckCircle size={20} weight="fill" /> : <Warning size={20} weight="fill" />}
          <span className="text-sm font-semibold">{data.balanced ? "Balanced — Assets equal Liabilities plus Equity." : "Out of balance."}</span>
        </div>
      )}

      {loading || !data ? <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#A1A1AA]">Loading…</div> : (
        <div className="grid md:grid-cols-2 gap-4">
          <div className="bg-white border border-[#E4E4E7]" data-testid="bs-assets">
            <Section title="Assets" items={data.assets} total={data.total_assets} priorTotal={data.prior_total_assets} totalLabel="Total Assets" color="#002FA7" totalTestid="bs-total-assets" comp={comp} />
          </div>
          <div className="space-y-4">
            <div className="bg-white border border-[#E4E4E7]" data-testid="bs-liabilities">
              <Section title="Liabilities" items={data.liabilities} total={data.total_liabilities} priorTotal={data.prior_total_liabilities} totalLabel="Total Liabilities" color="#52525B" totalTestid="bs-total-liabilities" comp={comp} />
            </div>
            <div className="bg-white border border-[#E4E4E7]" data-testid="bs-equity">
              <Section title="Equity" items={data.equity} total={data.total_equity} priorTotal={data.prior_total_equity} totalLabel="Total Equity" color="#A1A1AA" totalTestid="bs-total-equity" comp={comp} />
            </div>
            <div className="flex items-center justify-between px-6 py-4 bg-[#09090B] text-white">
              <span className="font-chivo font-bold">Liabilities + Equity</span>
              <span className="font-chivo font-black text-lg tabular">{zar(data.total_liabilities + data.total_equity)}</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Section({ title, items, total, priorTotal, totalLabel, color, totalTestid, comp }) {
  return (
    <>
      <div className="px-6 py-3 flex items-center justify-between border-b border-[#F4F4F5]">
        <div className="flex items-center gap-2"><span className="w-2.5 h-2.5" style={{ background: color }} /><span className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{title}</span></div>
        {comp && (
          <div className="flex items-center gap-8">
            <span className="text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] w-28 text-right">Prior Year</span>
            <span className="text-xs font-semibold uppercase tracking-wider text-[#52525B] w-28 text-right">Current</span>
          </div>
        )}
      </div>
      {items.length === 0 ? <div className="px-6 py-3 text-sm text-[#A1A1AA]">No balances</div> : items.map((r) => (
        <div key={r.code} className="flex items-center justify-between px-6 py-1.5 hover:bg-[#F8F9FA]">
          <span className="text-sm"><span className="font-mono-plex text-[#A1A1AA] mr-2">{r.code}</span>{r.name}</span>
          <div className="flex items-center gap-8">
            {comp && <span className="text-sm tabular text-[#A1A1AA] w-28 text-right">{zar(r.prior)}</span>}
            <span className="text-sm tabular w-28 text-right">{zar(r.amount)}</span>
          </div>
        </div>
      ))}
      <div className="flex items-center justify-between px-6 py-3 border-t-2 border-[#002FA7] font-chivo font-bold">
        <span className="text-sm">{totalLabel}</span>
        <div className="flex items-center gap-8">
          {comp && <span className="text-sm tabular text-[#A1A1AA] w-28 text-right">{zar(priorTotal)}</span>}
          <span className="text-sm tabular text-[#002FA7] w-28 text-right" data-testid={totalTestid}>{zar(total)}</span>
        </div>
      </div>
    </>
  );
}
