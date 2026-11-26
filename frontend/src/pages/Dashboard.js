import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar } from "../api";
import { motion } from "framer-motion";
import {
  TrendUp,
  TrendDown,
  Scales,
  Wallet,
  Receipt,
  ChartBar,
  ArrowUpRight,
  Package,
  Warning,
} from "@phosphor-icons/react";
import { BarChart, Bar, XAxis, YAxis, ResponsiveContainer, Cell } from "recharts";
import { Link } from "react-router-dom";

export default function Dashboard() {
  const { activeEntity, activeEntityId } = useAuth();
  const [summary, setSummary] = useState(null);
  const [recent, setRecent] = useState([]);
  const [lowStock, setLowStock] = useState([]);

  useEffect(() => {
    if (!activeEntityId) return;
    setSummary(null);
    client.get(`/entities/${activeEntityId}/summary`).then((r) => setSummary(r.data));
    client
      .get(`/entities/${activeEntityId}/journal-entries`)
      .then((r) => setRecent(r.data.slice(0, 6)));
    client.get(`/entities/${activeEntityId}/inventory/low-stock`).then((r) => setLowStock(r.data)).catch(() => setLowStock([]));
  }, [activeEntityId]);

  const cards = summary
    ? [
        { label: "Total Assets", value: summary.total_assets, icon: Wallet, tone: "neutral" },
        { label: "Total Liabilities", value: summary.total_liabilities, icon: Scales, tone: "neutral" },
        { label: "Revenue", value: summary.total_revenue, icon: TrendUp, tone: "pos" },
        { label: "Expenses", value: summary.total_expense, icon: TrendDown, tone: "neg" },
      ]
    : [];

  const chartData = summary
    ? [
        { name: "Assets", v: summary.total_assets, c: "var(--brand)" },
        { name: "Liabilities", v: summary.total_liabilities, c: "#52525B" },
        { name: "Equity", v: summary.total_equity, c: "#A1A1AA" },
        { name: "Revenue", v: summary.total_revenue, c: "#009951" },
        { name: "Expenses", v: summary.total_expense, c: "#E11D48" },
      ]
    : [];

  return (
    <div className="dashboard-page p-8">
      <div className="flex items-end justify-between mb-8">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Overview</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Dashboard</h1>
          <p className="text-[#52525B] text-sm mt-1">
            {activeEntity?.name} · {activeEntity?.base_currency}
          </p>
        </div>
        <Link
          to="/journals/new"
          data-testid="dashboard-new-journal"
          className="text-white text-sm font-semibold px-4 py-2.5 flex items-center gap-2 transition-opacity duration-150 hover:opacity-90"
          style={{ background: "var(--brand)" }}
        >
          New Journal Entry <ArrowUpRight size={16} weight="bold" />
        </Link>
      </div>

      {/* Metric cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {cards.map((c, i) => {
          const Icon = c.icon;
          return (
            <motion.div
              key={c.label}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.06 }}
              className="bg-white border border-[#E4E4E7] p-6"
              data-testid={`metric-${c.label.toLowerCase().replace(/ /g, "-")}`}
            >
              <div className="flex items-center justify-between">
                <span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">{c.label}</span>
                <Icon
                  size={18}
                  weight="bold"
                  className={c.tone === "pos" ? "text-[#009951]" : c.tone === "neg" ? "text-[#E11D48]" : "text-[#52525B]"}
                />
              </div>
              <div className="mt-3 font-chivo font-black text-2xl tracking-tighter tabular">
                {zar(c.value)}
              </div>
            </motion.div>
          );
        })}
      </div>

      {/* Low stock alerts */}
      {lowStock.length > 0 && (
        <div className="bg-white border border-[#D97706] mt-4" data-testid="low-stock-panel">
          <div className="flex items-center gap-2 px-6 py-4 border-b border-[#F4F4F5]">
            <Warning size={18} weight="fill" className="text-[#D97706]" />
            <span className="text-xs uppercase tracking-wider text-[#D97706] font-semibold">Low Stock — {lowStock.length} item{lowStock.length > 1 ? "s" : ""} at or below reorder level</span>
            <Link to="/inventory" className="ml-auto text-xs text-[#002FA7] font-semibold hover:underline" data-testid="low-stock-view">Manage →</Link>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3">
            {lowStock.map((it) => (
              <div key={it.id} data-testid={`low-stock-${it.id}`} className="flex items-center justify-between px-6 py-3 border-b border-r border-[#F4F4F5]">
                <div className="flex items-center gap-2"><Package size={15} weight="bold" className="text-[#A1A1AA]" /><span className="text-sm font-medium">{it.name}</span>{it.sku && <span className="text-xs text-[#A1A1AA] font-mono-plex">{it.sku}</span>}</div>
                <span className="text-sm tabular"><span className="text-[#E11D48] font-semibold">{it.quantity_on_hand}</span> <span className="text-[#A1A1AA]">/ {it.reorder_level}</span></span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Net income + chart */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 mt-4">
        <div className="dashboard-net-card text-white p-6 lg:col-span-1 flex flex-col justify-between min-h-[200px]">
          <div className="flex items-center justify-between">
            <span className="text-xs uppercase tracking-wider text-white/50 font-semibold">Net Income</span>
            <Receipt size={18} weight="bold" className="text-white/50" />
          </div>
          <div>
            <div
              className={`font-chivo font-black text-4xl tracking-tighter tabular ${
                summary && summary.net_income >= 0 ? "text-[#22c55e]" : "text-[#fb7185]"
              }`}
            >
              {summary ? zar(summary.net_income) : "—"}
            </div>
            <div className="text-white/40 text-xs mt-2">Revenue less expenses (posted entries)</div>
          </div>
        </div>

        <div className="bg-white border border-[#E4E4E7] p-6 lg:col-span-2 min-h-[200px]">
          <div className="flex items-center gap-2 mb-4">
            <ChartBar size={18} weight="bold" className="text-[#002FA7]" />
            <span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Balances by Category</span>
          </div>
          <ResponsiveContainer width="100%" height={180}>
            <BarChart data={chartData} margin={{ left: -10 }}>
              <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#52525B" }} axisLine={{ stroke: "#E4E4E7" }} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: "#A1A1AA" }} axisLine={false} tickLine={false} width={70}
                tickFormatter={(v) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(0)}k` : v)} />
              <Bar dataKey="v" radius={[2, 2, 0, 0]}>
                {chartData.map((d, i) => (
                  <Cell key={i} fill={d.c} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Recent activity */}
      <div className="bg-white border border-[#E4E4E7] mt-4">
        <div className="flex items-center justify-between px-6 py-4 border-b border-[#E4E4E7]">
          <span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Recent Journal Entries</span>
          <Link to="/journals" className="text-xs text-[#002FA7] font-semibold hover:underline" data-testid="view-all-journals">
            View all →
          </Link>
        </div>
        {recent.length === 0 ? (
          <div className="px-6 py-10 text-center text-sm text-[#A1A1AA]">No journal entries yet.</div>
        ) : (
          <table className="w-full">
            <thead>
              <tr className="text-left">
                {["Date", "Reference", "Narration", "Status", "Amount"].map((h, i) => (
                  <th key={h} className={`px-6 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 4 ? "text-right" : ""}`}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {recent.map((e) => (
                <tr key={e.id} className="border-t border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                  <td className="px-6 py-3 text-sm tabular">{e.date}</td>
                  <td className="px-6 py-3 text-sm font-medium">{e.reference}</td>
                  <td className="px-6 py-3 text-sm text-[#52525B] max-w-xs truncate">{e.narration || "—"}</td>
                  <td className="px-6 py-3"><StatusBadge status={e.status} /></td>
                  <td className="px-6 py-3 text-sm text-right tabular font-medium">{zar(e.total_debit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function StatusBadge({ status }) {
  const map = {
    posted: "border-[#009951] text-[#009951]",
    draft: "border-[#A1A1AA] text-[#A1A1AA]",
    void: "border-[#E11D48] text-[#E11D48]",
  };
  return (
    <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${map[status] || map.draft}`}>
      {status}
    </span>
  );
}
