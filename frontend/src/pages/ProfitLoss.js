import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { FilePdf, FileXls, TrendUp, TrendDown } from "@phosphor-icons/react";

export default function ProfitLoss() {
  const { activeEntityId, activeEntity } = useAuth();
  const start = new Date(new Date().getFullYear(), 0, 1).toISOString().slice(0, 10);
  const [dateFrom, setDateFrom] = useState(start);
  const [dateTo, setDateTo] = useState(new Date().toISOString().slice(0, 10));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/reports/profit-loss`, { params: { date_from: dateFrom, date_to: dateTo } })
      .then((r) => { setData(r.data); setLoading(false); });
  }, [activeEntityId, dateFrom, dateTo]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/reports/profit-loss/export?format=${format}&date_from=${dateFrom}&date_to=${dateTo}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `profit_loss.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  const comp = data?.has_prior;

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Profit &amp; Loss</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name}{comp ? " · with prior-year comparison" : ""}</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">From</label><input type="date" data-testid="pl-date-from" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">To</label><input type="date" data-testid="pl-date-to" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <button onClick={() => exportFile("pdf")} data-testid="export-pl-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-pl-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      {loading || !data ? <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#A1A1AA]">Loading…</div> : (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 bg-white border border-[#E4E4E7]">
            <HeaderRow comp={comp} />
            <Section title="Revenue" items={data.revenue} total={data.total_revenue} priorTotal={data.prior_total_revenue} color="#009951" testid="pl-revenue" comp={comp} />
            <Section title="Expenses" items={data.expense} total={data.total_expense} priorTotal={data.prior_total_expense} color="#E11D48" testid="pl-expense" comp={comp} />
            <div className="flex items-center justify-between px-6 py-4 bg-[#09090B] text-white">
              <span className="font-chivo font-bold text-lg">NET INCOME</span>
              <div className="flex items-center gap-8">
                {comp && <span className="font-chivo font-bold text-base tabular text-white/50 w-32 text-right" data-testid="pl-prior-net-income">{zar(data.prior_net_income)}</span>}
                <span className="font-chivo font-black text-xl tabular w-32 text-right" data-testid="pl-net-income">{zar(data.net_income)}</span>
              </div>
            </div>
          </div>
          <div className="space-y-4">
            <Card icon={TrendUp} label="Total Revenue" value={data.total_revenue} prior={comp ? data.prior_total_revenue : null} color="#009951" />
            <Card icon={TrendDown} label="Total Expenses" value={data.total_expense} prior={comp ? data.prior_total_expense : null} color="#E11D48" />
            <div className="bg-[#002FA7] text-white p-6">
              <div className="text-xs uppercase tracking-wider text-white/60 font-semibold">Net Margin</div>
              <div className="font-chivo font-black text-3xl tracking-tighter mt-2 tabular">
                {data.total_revenue ? `${((data.net_income / data.total_revenue) * 100).toFixed(1)}%` : "—"}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function HeaderRow({ comp }) {
  if (!comp) return null;
  return (
    <div className="flex items-center justify-between px-6 py-2 bg-[#F8F9FA] border-b border-[#E4E4E7]">
      <span className="text-xs font-semibold uppercase tracking-wider text-[#A1A1AA]">Account</span>
      <div className="flex items-center gap-8">
        <span className="text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] w-32 text-right">Prior Year</span>
        <span className="text-xs font-semibold uppercase tracking-wider text-[#52525B] w-32 text-right">Current</span>
      </div>
    </div>
  );
}

function Section({ title, items, total, priorTotal, color, testid, comp }) {
  return (
    <div className="border-b border-[#E4E4E7]" data-testid={testid}>
      <div className="px-6 py-3 flex items-center gap-2"><span className="w-2.5 h-2.5" style={{ background: color }} /><span className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{title}</span></div>
      {items.length === 0 ? <div className="px-6 pb-3 text-sm text-[#A1A1AA]">No activity</div> : items.map((r) => (
        <div key={r.code} className="flex items-center justify-between px-6 py-1.5 hover:bg-[#F8F9FA]">
          <span className="text-sm"><span className="font-mono-plex text-[#A1A1AA] mr-2">{r.code}</span>{r.name}</span>
          <div className="flex items-center gap-8">
            {comp && <span className="text-sm tabular text-[#A1A1AA] w-32 text-right">{zar(r.prior)}</span>}
            <span className="text-sm tabular w-32 text-right">{zar(r.amount)}</span>
          </div>
        </div>
      ))}
      <div className="flex items-center justify-between px-6 py-2 border-t border-[#F4F4F5] font-semibold">
        <span className="text-sm">Total {title}</span>
        <div className="flex items-center gap-8">
          {comp && <span className="text-sm tabular text-[#A1A1AA] w-32 text-right">{zar(priorTotal)}</span>}
          <span className="text-sm tabular w-32 text-right">{zar(total)}</span>
        </div>
      </div>
    </div>
  );
}

function Card({ icon: Icon, label, value, prior, color }) {
  const variance = prior != null ? value - prior : null;
  const pct = prior ? (variance / Math.abs(prior)) * 100 : null;
  return (
    <div className="bg-white border border-[#E4E4E7] p-6">
      <div className="flex items-center justify-between"><span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">{label}</span><Icon size={18} weight="bold" style={{ color }} /></div>
      <div className="font-chivo font-black text-2xl tracking-tighter mt-2 tabular">{zar(value)}</div>
      {prior != null && (
        <div className="mt-1 text-xs text-[#A1A1AA] flex items-center gap-2">
          <span>Prior {zar(prior)}</span>
          {pct != null && <span className={variance >= 0 ? "text-[#009951] font-semibold" : "text-[#E11D48] font-semibold"}>{variance >= 0 ? "▲" : "▼"} {Math.abs(pct).toFixed(1)}%</span>}
        </div>
      )}
    </div>
  );
}
