import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { FilePdf, FileXls } from "@phosphor-icons/react";

export default function AssetDisposals() {
  const { activeEntityId, activeEntity } = useAuth();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = {};
    if (from) params.date_from = from;
    if (to) params.date_to = to;
    client.get(`/entities/${activeEntityId}/reports/asset-disposals`, { params }).then((r) => { setData(r.data); setLoading(false); });
  }, [activeEntityId, from, to]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    const qs = `format=${format}${from ? `&date_from=${from}` : ""}${to ? `&date_to=${to}` : ""}`;
    fetch(`${API}/entities/${activeEntityId}/reports/asset-disposals/export?${qs}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `asset_disposals.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  const t = data?.totals || {};

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Asset Disposals</h1>
          <p className="text-[#52525B] text-sm mt-1">Proceeds, book value and gain/loss per period · {activeEntity?.name}</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">From</label><input type="date" data-testid="disposal-from" value={from} onChange={(e) => setFrom(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">To</label><input type="date" data-testid="disposal-to" value={to} onChange={(e) => setTo(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <button onClick={() => exportFile("pdf")} data-testid="export-disposal-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-disposal-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Asset", "Account", "Disposed", "Cost", "Accum. Dep.", "Book Value", "Proceeds", "Gain/(Loss)"].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 3 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : (data?.rows || []).length === 0 ? <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No asset disposals in this period.</td></tr>
            : data.rows.map((r, i) => (
              <tr key={i} data-testid={`disposal-row-${i}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA]">
                <td className="px-4 py-2.5 text-sm font-medium">{r.name}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{r.account}</td>
                <td className="px-4 py-2.5 text-sm tabular">{r.disposal_date}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(r.cost)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(r.accumulated_depreciation)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(r.book_value)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(r.proceeds)}</td>
                <td className={`px-4 py-2.5 text-sm text-right tabular font-medium ${r.gain_loss >= 0 ? "text-[#009951]" : "text-[#E11D48]"}`}>{r.gain_loss >= 0 ? "" : "("}{zar(Math.abs(r.gain_loss))}{r.gain_loss >= 0 ? "" : ")"}</td>
              </tr>
            ))}
            {(data?.rows || []).length > 0 && (
              <tr className="border-t border-[#E4E4E7] font-semibold bg-[#F8F9FA]" data-testid="disposal-totals">
                <td className="px-4 py-2.5 text-sm" colSpan={3}>Totals</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(t.cost)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(t.accumulated_depreciation)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(t.book_value)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(t.proceeds)}</td>
                <td className={`px-4 py-2.5 text-sm text-right tabular ${(t.gain_loss || 0) >= 0 ? "text-[#009951]" : "text-[#E11D48]"}`}>{(t.gain_loss || 0) >= 0 ? "" : "("}{zar(Math.abs(t.gain_loss || 0))}{(t.gain_loss || 0) >= 0 ? "" : ")"}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
