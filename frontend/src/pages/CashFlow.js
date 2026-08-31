import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { FilePdf, FileXls, ArrowDown, ArrowUp } from "@phosphor-icons/react";

export default function CashFlow() {
  const { activeEntityId, activeEntity } = useAuth();
  const start = new Date(new Date().getFullYear(), 0, 1).toISOString().slice(0, 10);
  const [dateFrom, setDateFrom] = useState(start);
  const [dateTo, setDateTo] = useState(new Date().toISOString().slice(0, 10));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/reports/cash-flow`, { params: { date_from: dateFrom, date_to: dateTo } })
      .then((r) => { setData(r.data); setLoading(false); });
  }, [activeEntityId, dateFrom, dateTo]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/reports/cash-flow/export?format=${format}&date_from=${dateFrom}&date_to=${dateTo}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `cash_flow.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  const sections = data ? [["Operating Activities", data.operating], ["Investing Activities", data.investing], ["Financing Activities", data.financing]] : [];

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Cash Flow Statement</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name}</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">From</label><input type="date" data-testid="cf-date-from" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">To</label><input type="date" data-testid="cf-date-to" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <button onClick={() => exportFile("pdf")} data-testid="export-cf-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7]"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-cf-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7]"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      {loading || !data ? <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#A1A1AA]">Loading…</div> : (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 bg-white border border-[#E4E4E7]">
            <div className="flex items-center justify-between px-6 py-3 border-b border-[#E4E4E7] bg-[#F8F9FA]">
              <span className="text-sm font-semibold">Opening Cash</span><span className="text-sm tabular font-medium" data-testid="cf-opening">{zar(data.opening)}</span>
            </div>
            {sections.map(([title, sec]) => (
              <div key={title} className="border-b border-[#E4E4E7]" data-testid={`cf-${title.split(' ')[0].toLowerCase()}`}>
                <div className="px-6 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#52525B]">{title}</div>
                {sec.items.length === 0 ? <div className="px-6 pb-2.5 text-sm text-[#A1A1AA]">No movement</div>
                : sec.items.map((i) => (
                  <div key={i.code} className="flex items-center justify-between px-6 py-1.5 hover:bg-[#F8F9FA]">
                    <span className="text-sm"><span className="font-mono-plex text-[#A1A1AA] mr-2">{i.code}</span>{i.name}</span>
                    <span className={`text-sm tabular ${i.amount < 0 ? "text-[#E11D48]" : ""}`}>{zar(i.amount)}</span>
                  </div>
                ))}
                <div className="flex items-center justify-between px-6 py-2 border-t border-[#F4F4F5] font-semibold">
                  <span className="text-sm">Net {title}</span><span className={`text-sm tabular ${sec.total < 0 ? "text-[#E11D48]" : ""}`}>{zar(sec.total)}</span>
                </div>
              </div>
            ))}
            <div className="flex items-center justify-between px-6 py-4 text-white" style={{ background: "var(--brand)" }}>
              <span className="font-chivo font-bold">Closing Cash</span><span className="font-chivo font-black text-xl tabular" data-testid="cf-closing">{zar(data.closing)}</span>
            </div>
          </div>
          <div className="space-y-4">
            <Card icon={data.net_change >= 0 ? ArrowUp : ArrowDown} label="Net Change in Cash" value={data.net_change} pos={data.net_change >= 0} />
            <Card label="Operating" value={data.operating.total} pos={data.operating.total >= 0} />
            <Card label="Investing" value={data.investing.total} pos={data.investing.total >= 0} />
            <Card label="Financing" value={data.financing.total} pos={data.financing.total >= 0} />
          </div>
        </div>
      )}
    </div>
  );
}

function Card({ icon: Icon, label, value, pos }) {
  return (
    <div className="bg-white border border-[#E4E4E7] p-5">
      <div className="flex items-center justify-between"><span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">{label}</span>{Icon && <Icon size={16} weight="bold" className={pos ? "text-[#009951]" : "text-[#E11D48]"} />}</div>
      <div className={`font-chivo font-black text-2xl tracking-tighter mt-1 tabular ${pos ? "" : "text-[#E11D48]"}`}>{zar(value)}</div>
    </div>
  );
}
