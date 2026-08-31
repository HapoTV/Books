import React, { useEffect, useState, useMemo } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, formatApiErrorDetail } from "../api";
import { Plus, PencilSimple, Trash, DownloadSimple, MagnifyingGlass, FileXls, FilePdf, UploadSimple } from "@phosphor-icons/react";
import { toast } from "sonner";

const TYPES = ["asset", "liability", "equity", "revenue", "expense"];
const TYPE_COLOR = {
  asset: "#002FA7",
  liability: "#52525B",
  equity: "#A1A1AA",
  revenue: "#009951",
  expense: "#E11D48",
};

const EMPTY = { code: "", name: "", account_type: "asset", account_subtype: "", is_group_account: false, is_active: true };

export default function Accounts() {
  const { activeEntityId, activeEntity } = useAuth();
  const [accounts, setAccounts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [modal, setModal] = useState(null); // {mode, data}

  const canEdit = activeEntity && ["owner", "admin", "accountant"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/accounts`).then((r) => {
      setAccounts(r.data);
      setLoading(false);
    });
  };
  useEffect(load, [activeEntityId]);

  const filtered = useMemo(() => {
    return accounts.filter((a) => {
      const s = search.toLowerCase();
      const matchSearch = !s || a.code.toLowerCase().includes(s) || a.name.toLowerCase().includes(s);
      const matchType = typeFilter === "all" || a.account_type === typeFilter;
      return matchSearch && matchType;
    });
  }, [accounts, search, typeFilter]);

  const save = async (form) => {
    try {
      if (modal.mode === "edit") {
        await client.put(`/entities/${activeEntityId}/accounts/${modal.data.id}`, form);
        toast.success("Account updated");
      } else {
        await client.post(`/entities/${activeEntityId}/accounts`, form);
        toast.success("Account created");
      }
      setModal(null);
      load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
    }
  };

  const remove = async (a) => {
    if (!window.confirm(`Delete account ${a.code} — ${a.name}?`)) return;
    try {
      const { data } = await client.delete(`/entities/${activeEntityId}/accounts/${a.id}`);
      toast.success(data.soft_deleted ? "Account deactivated (used in ledger)" : "Account deleted");
      load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
    }
  };

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    const url = `${API}/entities/${activeEntityId}/export/accounts?format=${format}`;
    fetch(url, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob())
      .then((blob) => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `chart_of_accounts.${format === "excel" ? "xlsx" : "pdf"}`;
        a.click();
      });
  };

  const parseCsv = (text) => {
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    if (lines.length === 0) return [];
    const header = lines[0].toLowerCase();
    const hasHeader = header.includes("code") && header.includes("name");
    const dataLines = hasHeader ? lines.slice(1) : lines;
    return dataLines.map((line) => {
      const cols = line.split(",").map((c) => c.trim().replace(/^"|"$/g, ""));
      return { code: cols[0] || "", name: cols[1] || "", account_type: cols[2] || "", account_subtype: cols[3] || "" };
    });
  };

  const onImportFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const text = await file.text();
    const rows = parseCsv(text);
    if (rows.length === 0) return toast.error("No rows found in CSV");
    try {
      const { data } = await client.post(`/entities/${activeEntityId}/accounts/import`, { rows });
      const msg = `Imported: ${data.created} created, ${data.updated} updated${data.errors.length ? `, ${data.errors.length} skipped` : ""}`;
      data.errors.length ? toast.warning(msg) : toast.success(msg);
      if (data.errors.length) console.warn("Import errors:", data.errors);
      load();
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail));
    }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Ledger Structure</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Chart of Accounts</h1>
          <p className="text-[#52525B] text-sm mt-1">{accounts.length} accounts · {activeEntity?.name}</p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => exportFile("pdf")} data-testid="export-accounts-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150">
            <FilePdf size={16} weight="bold" /> PDF
          </button>
          <button onClick={() => exportFile("excel")} data-testid="export-accounts-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150">
            <FileXls size={16} weight="bold" /> Excel
          </button>
          {canEdit && (
            <>
              <input type="file" accept=".csv" id="coa-import-input" data-testid="coa-import-input" onChange={onImportFile} className="hidden" />
              <button onClick={() => document.getElementById("coa-import-input").click()} data-testid="import-accounts-button" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150">
                <UploadSimple size={16} weight="bold" /> Import CSV
              </button>
            </>
          )}
          {canEdit && (
            <button onClick={() => setModal({ mode: "create", data: EMPTY })} data-testid="add-account-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
              <Plus size={16} weight="bold" /> Add Account
            </button>
          )}
        </div>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-3 mb-4 flex-wrap">
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <MagnifyingGlass size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#A1A1AA]" />
          <input
            data-testid="account-search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search code or name…"
            className="w-full pl-9 pr-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
          />
        </div>
        <div className="flex border border-[#E4E4E7] bg-white">
          {["all", ...TYPES].map((t) => (
            <button
              key={t}
              data-testid={`filter-type-${t}`}
              onClick={() => setTypeFilter(t)}
              className={`px-3 py-2.5 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 border-r border-[#E4E4E7] last:border-0 ${
                typeFilter === t ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"
              }`}
            >
              {t}
            </button>
          ))}
        </div>
      </div>

      {/* Table */}
      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Code", "Account Name", "Type", "Subtype", "Status", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left ${i === 5 ? "text-right" : ""}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No accounts found.</td></tr>
            ) : (
              filtered.map((a) => (
                <tr key={a.id} data-testid={`account-row-${a.code}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                  <td className="px-4 py-2.5 text-sm font-mono-plex font-medium tabular">{a.code}</td>
                  <td className="px-4 py-2.5 text-sm font-medium">{a.name}</td>
                  <td className="px-4 py-2.5">
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium capitalize">
                      <span className="w-2 h-2" style={{ background: TYPE_COLOR[a.account_type] }} />
                      {a.account_type}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-sm text-[#52525B]">{(a.account_subtype || "").replace(/_/g, " ")}</td>
                  <td className="px-4 py-2.5">
                    <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${a.is_active ? "border-[#009951] text-[#009951]" : "border-[#A1A1AA] text-[#A1A1AA]"}`}>
                      {a.is_active ? "Active" : "Inactive"}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    {canEdit && (
                      <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                        <button onClick={() => setModal({ mode: "edit", data: a })} data-testid={`edit-account-${a.code}`} className="p-1.5 hover:bg-[#E4E4E7]" title="Edit">
                          <PencilSimple size={15} weight="bold" />
                        </button>
                        <button onClick={() => remove(a)} data-testid={`delete-account-${a.code}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Delete">
                          <Trash size={15} weight="bold" />
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {modal && <AccountModal modal={modal} onClose={() => setModal(null)} onSave={save} />}
    </div>
  );
}

function AccountModal({ modal, onClose, onSave }) {
  const [form, setForm] = useState(modal.data);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="account-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]">
          <h3 className="font-chivo font-bold text-lg tracking-tight">{modal.mode === "edit" ? "Edit Account" : "New Account"}</h3>
        </div>
        <div className="p-6 space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Code">
              <input data-testid="account-code-input" value={form.code} onChange={(e) => set("code", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein font-mono-plex" />
            </Field>
            <Field label="Type">
              <select data-testid="account-type-select" value={form.account_type} onChange={(e) => set("account_type", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein capitalize">
                {TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
          </div>
          <Field label="Account Name">
            <input data-testid="account-name-input" value={form.name} onChange={(e) => set("name", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
          </Field>
          <Field label="Subtype">
            <input data-testid="account-subtype-input" value={form.account_subtype || ""} onChange={(e) => set("account_subtype", e.target.value)} placeholder="e.g. current_asset" className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
          </Field>
          <label className="flex items-center gap-2 text-sm cursor-pointer">
            <input type="checkbox" data-testid="account-active-checkbox" checked={form.is_active} onChange={(e) => set("is_active", e.target.checked)} className="w-4 h-4 accent-[#002FA7]" />
            Active
          </label>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} data-testid="account-cancel" className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA] transition-colors duration-150">Cancel</button>
          <button
            onClick={() => onSave(form)}
            disabled={!form.code || !form.name}
            data-testid="account-save"
            className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150 disabled:opacity-50"
          >
            Save
          </button>
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }) {
  return (
    <div>
      <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{label}</label>
      <div className="mt-1">{children}</div>
    </div>
  );
}
