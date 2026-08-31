import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { FilePdf, FileXls, Percent, ArrowUp, ArrowDown } from "@phosphor-icons/react";

export default function VATReport() {
  const { activeEntityId, activeEntity } = useAuth();
  const [month, setMonth] = useState(new Date().toISOString().slice(0, 7));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/reports/vat-summary`, { params: { month } })
      .then((r) => { setData(r.data); setLoading(false); });
  }, [activeEntityId, month]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/reports/vat-summary/export?format=${format}&month=${month}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `vat_summary.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  const payable = (data?.net_vat || 0) >= 0;

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">VAT Summary</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name}</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">Period (month)</label><input type="month" data-testid="vat-month" value={month} onChange={(e) => setMonth(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <button onClick={() => exportFile("pdf")} data-testid="export-vat-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-vat-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      {loading || !data ? <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#A1A1AA]">Loading…</div> : (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 bg-white border border-[#E4E4E7]">
            <div className="px-6 py-3 border-b border-[#E4E4E7] text-xs font-semibold uppercase tracking-wider text-[#52525B]">VAT period {data.date_from} → {data.date_to}</div>
            <Row label="Output VAT (on sales)" hint="Collected on sales invoices" value={data.output_vat} testid="vat-output" />
            <Row label="Input VAT (on purchases)" hint="Reclaimable on supplier bills" value={data.input_vat} testid="vat-input" />
            <div className="flex items-center justify-between px-6 py-4 bg-[#09090B] text-white">
              <span className="font-chivo font-bold text-lg">{payable ? "NET VAT PAYABLE" : "NET VAT REFUNDABLE"}</span>
              <span className="font-chivo font-black text-xl tabular" data-testid="vat-net">{zar(Math.abs(data.net_vat))}</span>
            </div>
            <div className="grid grid-cols-2 border-t border-[#E4E4E7]">
              <div className="px-6 py-4 border-r border-[#E4E4E7]"><div className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Sales excl. VAT</div><div className="font-chivo font-bold text-xl tabular mt-1">{zar(data.sales_ex_vat)}</div></div>
              <div className="px-6 py-4"><div className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Purchases excl. VAT</div><div className="font-chivo font-bold text-xl tabular mt-1">{zar(data.purchases_ex_vat)}</div></div>
            </div>
          </div>
          <div className="space-y-4">
            <Card icon={ArrowUp} label="Output VAT" value={data.output_vat} color="#009951" />
            <Card icon={ArrowDown} label="Input VAT" value={data.input_vat} color="#E11D48" />
            <div className="p-6 text-white" style={{ background: payable ? "#002FA7" : "#009951" }}>
              <div className="text-xs uppercase tracking-wider text-white/60 font-semibold flex items-center gap-1"><Percent size={14} weight="bold" /> {payable ? "Payable to SARS" : "Refund due"}</div>
              <div className="font-chivo font-black text-3xl tracking-tighter mt-2 tabular">{zar(Math.abs(data.net_vat))}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Row({ label, hint, value, testid }) {
  return (
    <div className="flex items-center justify-between px-6 py-4 border-b border-[#F4F4F5]" data-testid={testid}>
      <div><div className="text-sm font-medium">{label}</div><div className="text-xs text-[#A1A1AA]">{hint}</div></div>
      <span className="text-base tabular font-semibold">{zar(value)}</span>
    </div>
  );
}

function Card({ icon: Icon, label, value, color }) {
  return (
    <div className="bg-white border border-[#E4E4E7] p-6">
      <div className="flex items-center justify-between"><span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">{label}</span><Icon size={18} weight="bold" style={{ color }} /></div>
      <div className="font-chivo font-black text-2xl tracking-tighter mt-2 tabular">{zar(value)}</div>
    </div>
  );
}
