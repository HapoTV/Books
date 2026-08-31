import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { FilePdf, FileXls, Percent } from "@phosphor-icons/react";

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
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `vat201.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  const payable = (data?.net_vat || 0) >= 0;

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">VAT201 Return</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name} · SARS-style output vs input tax</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">Tax period (month)</label><input type="month" data-testid="vat-month" value={month} onChange={(e) => setMonth(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <button onClick={() => exportFile("pdf")} data-testid="export-vat-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-vat-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      {loading || !data ? <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#A1A1AA]">Loading…</div> : (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 bg-white border border-[#E4E4E7]">
            <div className="px-6 py-3 border-b border-[#E4E4E7] text-xs font-semibold uppercase tracking-wider text-[#52525B]">Tax period {data.date_from} → {data.date_to}</div>

            <SectionHeader label="Output Tax — Supplies" />
            <Field box="1" label="Standard-rated supplies (excl. VAT)" value={data.standard_rated_supplies} testid="vat-standard-supplies" />
            <Field box="2" label="Zero-rated supplies" value={data.zero_rated_supplies} testid="vat-zero-supplies" />
            <Field box="4" label="Output VAT (15%)" value={data.output_vat} strong testid="vat-output" />

            <SectionHeader label="Input Tax — Purchases" />
            <Field box="14" label="Purchases & expenses (excl. VAT)" value={data.purchases_ex_vat} testid="vat-purchases" />
            <Field box="15" label="Input VAT" value={data.input_vat} strong testid="vat-input" />

            <div className="flex items-center justify-between px-6 py-4 bg-[#09090B] text-white">
              <span className="font-chivo font-bold text-lg flex items-center gap-2"><span className="text-white/50 text-sm font-mono-plex">20</span> {payable ? "VAT PAYABLE TO SARS" : "VAT REFUNDABLE"}</span>
              <span className="font-chivo font-black text-xl tabular" data-testid="vat-net">{zar(Math.abs(data.net_vat))}</span>
            </div>
          </div>
          <div className="space-y-4">
            <div className="bg-white border border-[#E4E4E7] p-6"><div className="flex items-center justify-between"><span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Total Supplies (excl. VAT)</span></div><div className="font-chivo font-black text-2xl tracking-tighter mt-2 tabular">{zar(data.total_supplies)}</div></div>
            <div className="bg-white border border-[#E4E4E7] p-6"><div className="flex items-center justify-between"><span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Output VAT</span><Percent size={16} weight="bold" className="text-[#009951]" /></div><div className="font-chivo font-black text-2xl tracking-tighter mt-2 tabular">{zar(data.output_vat)}</div></div>
            <div className="bg-white border border-[#E4E4E7] p-6"><div className="flex items-center justify-between"><span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Input VAT</span><Percent size={16} weight="bold" className="text-[#E11D48]" /></div><div className="font-chivo font-black text-2xl tracking-tighter mt-2 tabular">{zar(data.input_vat)}</div></div>
            <div className="p-6 text-white" style={{ background: payable ? "#002FA7" : "#009951" }}>
              <div className="text-xs uppercase tracking-wider text-white/60 font-semibold">{payable ? "Field 20 · Payable" : "Field 20 · Refund"}</div>
              <div className="font-chivo font-black text-3xl tracking-tighter mt-2 tabular">{zar(Math.abs(data.net_vat))}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function SectionHeader({ label }) {
  return <div className="px-6 py-2.5 bg-[#F8F9FA] border-b border-[#E4E4E7] text-xs font-semibold uppercase tracking-wider text-[#52525B]">{label}</div>;
}

function Field({ box, label, value, strong, testid }) {
  return (
    <div className="flex items-center justify-between px-6 py-3 border-b border-[#F4F4F5]" data-testid={testid}>
      <div className="flex items-center gap-3">
        <span className="text-xs font-mono-plex text-[#A1A1AA] w-6">{box}</span>
        <span className={`text-sm ${strong ? "font-semibold" : ""}`}>{label}</span>
      </div>
      <span className={`text-sm tabular ${strong ? "font-semibold" : ""}`}>{zar(value)}</span>
    </div>
  );
}
