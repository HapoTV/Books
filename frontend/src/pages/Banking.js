import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Plus, UploadSimple, Bank, ArrowLeft, LinkSimple, Sparkle, ArrowsClockwise, Trash, Gear, FilePdf, Stack, CheckCircle } from "@phosphor-icons/react";
import { toast } from "sonner";

export default function Banking() {
  const { activeEntityId, activeEntity } = useAuth();
  const [accounts, setAccounts] = useState([]);
  const [glAccounts, setGlAccounts] = useState([]);
  const [accountsLoading, setAccountsLoading] = useState(true);
  const [accountsError, setAccountsError] = useState("");
  const [selected, setSelected] = useState(null);
  const [showAdd, setShowAdd] = useState(false);
  const [showRules, setShowRules] = useState(false);
  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = useCallback(() => {
    if (!activeEntityId) {
      setAccounts([]);
      setGlAccounts([]);
      setAccountsError("");
      setAccountsLoading(false);
      return;
    }

    setAccountsLoading(true);
    setAccountsError("");
    client.get(`/entities/${activeEntityId}/bank-accounts`)
      .then((r) => setAccounts(r.data))
      .catch((e) => {
        const message = formatApiErrorDetail(e.response?.data?.detail);
        setAccountsError(message);
        toast.error(message);
      })
      .finally(() => setAccountsLoading(false));
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } })
      .then((r) => setGlAccounts(r.data.filter((a) => a.account_subtype === "bank" || a.account_subtype === "cash")))
      .catch((e) => toast.error(formatApiErrorDetail(e.response?.data?.detail)));
  }, [activeEntityId]);
  useEffect(() => { load(); }, [load]);

  if (selected) return <Reconcile bank={selected} entityId={activeEntityId} onBack={() => { setSelected(null); load(); }} canEdit={canEdit} />;

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Banking</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Bank Accounts</h1>
          <p className="text-[#52525B] text-sm mt-1">
            {accountsLoading && accounts.length === 0 ? "Loading accounts…" : `${accounts.length} accounts`} · {activeEntity?.name}
          </p>
        </div>
        {canEdit && (
          <div className="flex items-center gap-2">
            <button onClick={() => setShowRules(true)} data-testid="feed-rules-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150">
              <Gear size={16} weight="bold" /> Feed Rules
            </button>
            <button onClick={() => setShowAdd(true)} data-testid="add-bank-account-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 text-white transition-colors duration-150" style={{ background: "var(--brand)" }}>
              <Plus size={16} weight="bold" /> Add Bank Account
            </button>
          </div>
        )}
      </div>

      {accountsLoading && accounts.length === 0 ? (
        <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#52525B]" role="status" data-testid="bank-accounts-loading">
          Loading bank accounts…
        </div>
      ) : accountsError && accounts.length === 0 ? (
        <div className="bg-white border border-[#E4E4E7] p-6 text-center text-sm text-[#E11D48]" role="alert" data-testid="bank-accounts-error">
          Could not load bank accounts: {accountsError}
          <button onClick={load} className="ml-2 font-semibold text-[#002FA7] hover:underline">Try again</button>
        </div>
      ) : accounts.length === 0 ? (
        <div className="bg-white border border-[#E4E4E7] p-10 text-center text-sm text-[#A1A1AA]">No bank accounts yet. Add one linked to a GL cash/bank account.</div>
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {accounts.map((a) => (
            <button key={a.id} data-testid={`bank-account-${a.id}`} onClick={() => setSelected(a)} className="text-left bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150 p-5">
              <div className="flex items-center justify-between">
                <div className="w-10 h-10 flex items-center justify-center" style={{ background: "var(--brand)" }}><Bank size={20} weight="bold" color="#fff" /></div>
                {a.unreconciled_count > 0 && <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border border-[#D97706] text-[#D97706]">{a.unreconciled_count} to review</span>}
              </div>
              <div className="font-chivo font-bold text-lg tracking-tight mt-3">{a.name}</div>
              <div className="text-xs text-[#A1A1AA] font-mono-plex">{a.account_number || "—"} · GL {a.gl_account_code}</div>
              <div className="mt-3 text-2xl font-chivo font-black tabular tracking-tighter">{zar(a.current_balance)}</div>
              <div className="text-xs text-[#52525B] mt-2 flex items-center gap-1"><LinkSimple size={13} /> Open reconciliation →</div>
            </button>
          ))}
        </div>
      )}

      {showAdd && <AddBankModal glAccounts={glAccounts} entityId={activeEntityId} onClose={() => setShowAdd(false)} onDone={() => { setShowAdd(false); load(); }} />}
      {showRules && <RulesModal entityId={activeEntityId} canEdit={canEdit} onClose={() => setShowRules(false)} />}
    </div>
  );
}

function RulesModal({ entityId, canEdit, onClose }) {
  const [rules, setRules] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [matchText, setMatchText] = useState("");
  const [direction, setDirection] = useState("any");
  const [accountId, setAccountId] = useState("");

  const load = useCallback(
    () => client.get(`/entities/${entityId}/bank-rules`).then((r) => setRules(r.data)),
    [entityId],
  );
  useEffect(() => {
    load();
    client.get(`/entities/${entityId}/accounts`, { params: { include_inactive: false } }).then((r) => setAccounts(r.data));
  }, [entityId, load]);

  const add = async () => {
    if (!matchText.trim() || !accountId) return toast.error("Enter a keyword and pick an account");
    try {
      await client.post(`/entities/${entityId}/bank-rules`, { match_text: matchText.trim(), direction, account_id: accountId });
      toast.success("Rule added"); setMatchText(""); setAccountId(""); setDirection("any"); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const del = async (id) => {
    try { await client.delete(`/entities/${entityId}/bank-rules/${id}`); toast.success("Rule removed"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-xl fade-up max-h-[90vh] overflow-auto" onClick={(e) => e.stopPropagation()} data-testid="feed-rules-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]">
          <h3 className="font-chivo font-bold text-lg tracking-tight">Bank Feed Rules</h3>
          <p className="text-xs text-[#52525B] mt-1">Auto-suggest a category when a bank line's description contains a keyword.</p>
        </div>
        <div className="p-6 space-y-4">
          {canEdit && (
            <div className="grid grid-cols-12 gap-2 items-end border border-[#E4E4E7] p-3 bg-[#F8F9FA]">
              <div className="col-span-4">
                <label className="text-[10px] font-semibold uppercase tracking-wider text-[#52525B]">Keyword</label>
                <input data-testid="rule-keyword-input" value={matchText} onChange={(e) => setMatchText(e.target.value)} placeholder="bank charge" className="w-full mt-1 px-2 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
              </div>
              <div className="col-span-3">
                <label className="text-[10px] font-semibold uppercase tracking-wider text-[#52525B]">When</label>
                <select data-testid="rule-direction-select" value={direction} onChange={(e) => setDirection(e.target.value)} className="w-full mt-1 px-2 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                  <option value="any">Any</option>
                  <option value="out">Money out</option>
                  <option value="in">Money in</option>
                </select>
              </div>
              <div className="col-span-4">
                <label className="text-[10px] font-semibold uppercase tracking-wider text-[#52525B]">Category</label>
                <select data-testid="rule-account-select" value={accountId} onChange={(e) => setAccountId(e.target.value)} className="w-full mt-1 px-2 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                  <option value="">Account…</option>
                  {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                </select>
              </div>
              <div className="col-span-1">
                <button onClick={add} data-testid="rule-add-button" className="w-full text-white py-2 flex items-center justify-center" style={{ background: "var(--brand)" }}><Plus size={16} weight="bold" /></button>
              </div>
            </div>
          )}
          <div className="border border-[#E4E4E7]">
            <table className="w-full">
              <thead><tr className="border-b border-[#E4E4E7]">{["Keyword", "When", "Category", ""].map((h, i) => <th key={i} className={`px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 3 ? "text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
              <tbody>
                {rules.length === 0 ? <tr><td colSpan={4} className="px-3 py-6 text-center text-sm text-[#A1A1AA]">No rules yet.</td></tr>
                : rules.map((r) => (
                  <tr key={r.id} data-testid={`rule-row-${r.id}`} className="border-b border-[#F4F4F5]">
                    <td className="px-3 py-2 text-sm font-medium">{r.match_text}</td>
                    <td className="px-3 py-2 text-sm capitalize">{r.direction}</td>
                    <td className="px-3 py-2 text-sm">{r.account_code} — {r.account_name}</td>
                    <td className="px-3 py-2 text-right">{canEdit && <button onClick={() => del(r.id)} data-testid={`rule-delete-${r.id}`} className="p-1.5 text-[#A1A1AA] hover:text-[#E11D48]"><Trash size={14} weight="bold" /></button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Done</button>
        </div>
      </div>
    </div>
  );
}

function AddBankModal({ glAccounts, entityId, onClose, onDone }) {
  const [name, setName] = useState("");
  const [number, setNumber] = useState("");
  const [gl, setGl] = useState(glAccounts[0]?.id || "");
  const save = async () => {
    try {
      await client.post(`/entities/${entityId}/bank-accounts`, { name, account_number: number, gl_account_id: gl });
      toast.success("Bank account added"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="add-bank-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">New Bank Account</h3></div>
        <div className="p-6 space-y-4">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Name</label><input data-testid="bank-name-input" value={name} onChange={(e) => setName(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" placeholder="FNB Cheque Account" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Account Number</label><input data-testid="bank-number-input" value={number} onChange={(e) => setNumber(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein font-mono-plex" /></div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Linked GL Account</label>
            <select data-testid="bank-gl-select" value={gl} onChange={(e) => setGl(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
              {glAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
            </select>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={save} disabled={!name || !gl} data-testid="bank-save" className="px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: "var(--brand)" }}>Save</button>
        </div>
      </div>
    </div>
  );
}

const CSV_MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };
function parseCsvDate(s) {
  if (!s) return "";
  s = s.trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  let m = s.match(/^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$/); // DD/MM/YYYY
  if (m) { let [, d, mo, y] = m; y = y.length === 2 ? "20" + y : y; return `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`; }
  m = s.match(/^(\d{1,2})\s+([A-Za-z]{3,})\s+(\d{2,4})$/); // 09 Mar 26
  if (m) { const mo = CSV_MONTHS[m[2].slice(0, 3).toLowerCase()]; if (mo) { const y = m[3].length === 2 ? "20" + m[3] : m[3]; return `${y}-${String(mo).padStart(2, "0")}-${String(m[1]).padStart(2, "0")}`; } }
  return "";
}
function parseBankCsv(text) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return [];
  const split = (l) => l.split(",").map((x) => x.trim().replace(/^"|"$/g, ""));
  const headerCells = split(lines[0]).map((h) => h.toLowerCase());
  const known = ["date", "description", "amount", "payments", "payment", "deposits", "deposit", "debit", "credit", "bank fees", "fees", "fee", "balance", "narration", "details"];
  const hasHeader = headerCells.some((h) => known.includes(h));
  const idx = (names) => headerCells.findIndex((h) => names.includes(h));
  const di = hasHeader ? idx(["date"]) : 0;
  const desci = hasHeader ? idx(["description", "narration", "details", "desc"]) : 1;
  const amti = hasHeader ? idx(["amount"]) : 2;
  const payi = hasHeader ? idx(["payments", "payment", "debit", "withdrawals"]) : -1;
  const depi = hasHeader ? idx(["deposits", "deposit", "credit"]) : -1;
  const feei = hasHeader ? idx(["bank fees", "fees", "fee", "bank fee"]) : -1;
  const num = (s) => parseFloat((s || "").replace(/[^0-9.\-]/g, "")) || 0;
  const rows = [];
  for (const line of hasHeader ? lines.slice(1) : lines) {
    const c = split(line);
    const date = parseCsvDate(c[di >= 0 ? di : 0]);
    if (!date) continue;
    let amount = 0, direction = null;
    if (payi >= 0 || depi >= 0) {
      const dep = depi >= 0 ? Math.abs(num(c[depi])) : 0;
      const pay = payi >= 0 ? Math.abs(num(c[payi])) : 0;
      const fee = feei >= 0 ? Math.abs(num(c[feei])) : 0;
      if (dep) { amount = dep; direction = "in"; }
      else if (pay || fee) { amount = pay || fee; direction = "out"; }
    } else {
      const v = num(c[amti >= 0 ? amti : 2]);
      direction = v >= 0 ? "in" : "out"; amount = Math.abs(v);
    }
    if (!amount) continue;
    rows.push({ date, description: c[desci >= 0 ? desci : 1] || "", amount, direction });
  }
  return rows;
}

function Reconcile({ bank, entityId, onBack, canEdit }) {
  const [txns, setTxns] = useState([]);
  const [glAccounts, setGlAccounts] = useState([]);
  const [statusFilter, setStatusFilter] = useState("all");
  const [panel, setPanel] = useState(null); // txn being reconciled
  const fileRef = React.useRef(null);
  const pdfRef = React.useRef(null);
  const [extracting, setExtracting] = useState(false);
  const [extractMsg, setExtractMsg] = useState("");
  const [showStatements, setShowStatements] = useState(false);
  const [batches, setBatches] = useState([]);
  const mountedRef = React.useRef(true);
  React.useEffect(() => () => { mountedRef.current = false; }, []);

  const loadBatches = () => client.get(`/entities/${entityId}/bank-accounts/${bank.id}/batches`).then((r) => setBatches(r.data));
  const [reconciling, setReconciling] = useState(false);
  const reconcileAll = async () => {
    setReconciling(true);
    try {
      const { data } = await client.post(`/entities/${entityId}/bank-accounts/${bank.id}/reconcile-all`);
      if (data.matched > 0) toast.success(`Auto-matched ${data.matched} transaction${data.matched === 1 ? "" : "s"}`);
      else toast.info("No confident matches found to auto-reconcile.");
      load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setReconciling(false); }
  };
  const deleteBatch = async (b) => {
    if (!window.confirm(`Delete "${b.statement_name}" (${b.count} transactions)? This also removes any journal entries created from them.`)) return;
    try {
      const { data } = await client.delete(`/entities/${entityId}/bank-accounts/${bank.id}/batches/${b.batch_id}`);
      toast.success(`Deleted ${data.deleted} transactions${data.entries_removed ? ` and ${data.entries_removed} entries` : ""}`);
      loadBatches(); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  const load = () => {
    const params = statusFilter !== "all" ? { status: statusFilter } : {};
    client.get(`/entities/${entityId}/bank-accounts/${bank.id}/transactions`, { params }).then((r) => setTxns(r.data));
  };
  useEffect(load, [bank.id, statusFilter, entityId]);
  useEffect(() => {
    client.get(`/entities/${entityId}/accounts`, { params: { include_inactive: false } }).then((r) => setGlAccounts(r.data));
  }, [entityId]);

  const onFile = async (e) => {
    const file = e.target.files?.[0]; e.target.value = "";
    if (!file) return;
    const rows = parseBankCsv(await file.text());
    if (rows.length === 0) return toast.error("Could not read any transactions. Expected columns like Date, Description, Payments, Deposits (or Amount).");
    try {
      const { data } = await client.post(`/entities/${entityId}/bank-accounts/${bank.id}/import`, { rows, statement_name: file.name });
      toast.success(`Imported ${data.imported} transactions`); load();
    } catch (err) { toast.error(formatApiErrorDetail(err.response?.data?.detail)); }
  };

  const onPdf = async (e) => {
    const file = e.target.files?.[0]; e.target.value = "";
    if (!file) return;
    setExtracting(true); setExtractMsg("Uploading statement…");
    try {
      const form = new FormData(); form.append("file", file);
      const { data } = await client.post(`/entities/${entityId}/bank-accounts/${bank.id}/ai-extract`, form, { headers: { "Content-Type": "multipart/form-data" }, timeout: 60000 });
      const jobId = data.job_id;
      setExtractMsg("Reading statement with AI… this can take a minute or two for long statements.");
      let done = false, tries = 0;
      while (!done && tries < 150) {
        await new Promise((r) => setTimeout(r, 4000)); tries++;
        if (!mountedRef.current) return;
        const { data: job } = await client.get(`/entities/${entityId}/bank-accounts/${bank.id}/ai-extract/${jobId}`);
        if (!mountedRef.current) return;
        if (job.status === "done") {
          done = true;
          if (!job.rows || job.rows.length === 0) { toast.error("No transactions found in the statement."); break; }
          const { data: imp } = await client.post(`/entities/${entityId}/bank-accounts/${bank.id}/import`, { rows: job.rows, statement_name: data.statement_name });
          toast.success(`Imported ${imp.imported} transactions from the statement`); load();
        } else if (job.status === "error") { done = true; toast.error(job.error || "Extraction failed"); }
      }
      if (!done) toast.error("Still processing — please try again shortly.");
    } catch (err) { toast.error(formatApiErrorDetail(err.response?.data?.detail)); }
    finally { setExtracting(false); setExtractMsg(""); }
  };

  return (
    <div className="p-8">
      <button onClick={onBack} data-testid="back-to-banking" className="flex items-center gap-1.5 text-sm text-[#52525B] hover:text-[#002FA7] transition-colors duration-150 mb-4"><ArrowLeft size={16} weight="bold" /> Back to bank accounts</button>
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reconciliation</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">{bank.name}</h1>
          <p className="text-[#52525B] text-sm mt-1">Balance {zar(bank.current_balance)} · GL {bank.gl_account_code}</p>
        </div>
        {canEdit && (
          <div className="flex items-center gap-2">
            <input ref={fileRef} type="file" accept=".csv" className="hidden" onChange={onFile} data-testid="bank-csv-input" />
            <input ref={pdfRef} type="file" accept="application/pdf" className="hidden" onChange={onPdf} data-testid="bank-pdf-input" />
            <button onClick={() => pdfRef.current?.click()} disabled={extracting} data-testid="import-bank-pdf" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] disabled:opacity-50"><Sparkle size={16} weight="fill" /> {extracting ? "Reading…" : "Import PDF"}</button>
            <button onClick={() => fileRef.current?.click()} data-testid="import-bank-csv" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 text-white" style={{ background: "var(--brand)" }}><UploadSimple size={16} weight="bold" /> Import CSV</button>
            <button onClick={reconcileAll} disabled={reconciling} data-testid="reconcile-all" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#009951] hover:bg-[#007a41] text-white disabled:opacity-50"><CheckCircle size={16} weight="bold" /> {reconciling ? "Matching…" : "Reconcile All"}</button>
            <button onClick={() => { setShowStatements(true); loadBatches(); }} data-testid="manage-statements" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 border border-[#E4E4E7] hover:bg-[#F8F9FA]"><Stack size={16} weight="bold" /> Statements</button>
          </div>
        )}
      </div>

      {extracting && <div className="mb-4 px-4 py-3 bg-[#EEF2FF] border border-[#002FA7]/30 text-sm text-[#002FA7] flex items-center gap-2" data-testid="bank-extract-status"><Sparkle size={15} weight="fill" className="animate-pulse" /> {extractMsg}</div>}

      <div className="flex border border-[#E4E4E7] bg-white mb-4 w-fit">
        {["all", "unreconciled", "matched"].map((s) => (
          <button key={s} data-testid={`txn-filter-${s}`} onClick={() => setStatusFilter(s)} className={`px-3 py-2 text-xs font-semibold uppercase tracking-wider border-r border-[#E4E4E7] last:border-0 ${statusFilter === s ? "text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`} style={statusFilter === s ? { background: "var(--brand)" } : {}}>{s}</button>
        ))}
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Date", "Description", "Money In", "Money Out", "Status", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 2 && i <= 3 ? "text-right" : "text-left"} ${i === 5 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {txns.length === 0 ? <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No transactions. Import a bank CSV (date, description, amount).</td></tr>
            : txns.map((t) => (
              <tr key={t.id} data-testid={`txn-row-${t.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                <td className="px-4 py-2.5 text-sm tabular">{t.date}</td>
                <td className="px-4 py-2.5 text-sm">{t.description || "—"}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular text-[#009951]">{t.direction === "in" ? zar(t.amount) : ""}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular text-[#E11D48]">{t.direction === "out" ? zar(t.amount) : ""}</td>
                <td className="px-4 py-2.5">
                  {t.status === "matched"
                    ? <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border border-[#009951] text-[#009951]">Matched {t.matched_reference || ""}</span>
                    : <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border border-[#D97706] text-[#D97706]">Unreconciled</span>}
                </td>
                <td className="px-4 py-2.5 text-right">
                  {canEdit && (t.status === "matched"
                    ? <button onClick={async () => { await client.post(`/entities/${entityId}/bank-transactions/${t.id}/unmatch`); toast.success("Unmatched"); load(); }} data-testid={`unmatch-${t.id}`} className="text-xs text-[#52525B] hover:text-[#E11D48] font-medium flex items-center gap-1 ml-auto"><ArrowsClockwise size={13} /> Unmatch</button>
                    : <div className="flex items-center gap-3 justify-end">
                        {t.suggested_match && (
                          <button
                            onClick={async () => {
                              try { await client.post(`/entities/${entityId}/bank-transactions/${t.id}/match`, { journal_entry_id: t.suggested_match.journal_entry_id }); toast.success(`Matched to ${t.suggested_match.reference || "ledger"}`); load(); }
                              catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
                            }}
                            data-testid={`auto-match-${t.id}`}
                            title={`${t.suggested_match.date || ""} · ${t.suggested_match.narration || t.suggested_match.source_type || ""}`}
                            className="text-xs font-semibold flex items-center gap-1 px-2 py-1 bg-[#EEF2FF] border border-[#C7D2FE] text-[#002FA7] hover:bg-[#E0E7FF]">
                            <Sparkle size={12} weight="fill" /> Match {t.suggested_match.reference || ""}
                          </button>
                        )}
                        <button onClick={() => setPanel(t)} data-testid={`reconcile-${t.id}`} className="text-xs font-semibold flex items-center gap-1" style={{ color: "var(--brand)" }}><LinkSimple size={13} weight="bold" /> Reconcile</button>
                      </div>)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {panel && <ReconcilePanel txn={panel} entityId={entityId} glAccounts={glAccounts} onClose={() => setPanel(null)} onDone={() => { setPanel(null); load(); }} />}
      {showStatements && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={() => setShowStatements(false)}>
          <div className="bg-white border border-[#E4E4E7] w-full max-w-2xl max-h-[85vh] overflow-auto fade-up relative z-10" onClick={(e) => e.stopPropagation()} data-testid="statements-modal">
            <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Uploaded statements</h3><p className="text-xs text-[#52525B] mt-1">Delete a statement to remove its transactions (and any entries created from them) if it imported incorrectly or duplicated.</p></div>
            <div className="p-4">
              {batches.length === 0 ? <div className="text-sm text-[#A1A1AA] text-center py-8">No imports found for this account.</div>
              : (
                <table className="w-full">
                  <thead><tr className="border-b border-[#E4E4E7]">{["Statement", "Period", "Txns", "Reconciled", ""].map((h, i) => <th key={i} className={`px-3 py-2 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 2 && i <= 3 ? "text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
                  <tbody>
                    {batches.map((b) => (
                      <tr key={b.batch_id} data-testid={`statement-row-${b.batch_id}`} className="border-b border-[#F4F4F5]">
                        <td className="px-3 py-2.5 text-sm">{b.statement_name}</td>
                        <td className="px-3 py-2.5 text-sm tabular text-[#52525B]">{b.date_from} → {b.date_to}</td>
                        <td className="px-3 py-2.5 text-sm text-right tabular">{b.count}</td>
                        <td className="px-3 py-2.5 text-sm text-right tabular">{b.reconciled}</td>
                        <td className="px-3 py-2.5 text-right"><button onClick={() => deleteBatch(b)} data-testid={`delete-statement-${b.batch_id}`} className="p-1.5 text-[#E11D48] hover:bg-[#FEE2E2]" title="Delete statement"><Trash size={15} weight="bold" /></button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end"><button onClick={() => setShowStatements(false)} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Close</button></div>
          </div>
        </div>
      )}
    </div>
  );
}

function ReconcilePanel({ txn, entityId, glAccounts, onClose, onDone }) {
  const [tab, setTab] = useState("match");
  const [suggestions, setSuggestions] = useState([]);
  const [account, setAccount] = useState(txn.suggested_account_id || "");
  const [desc, setDesc] = useState(txn.description || "");

  useEffect(() => {
    client.get(`/entities/${entityId}/bank-transactions/${txn.id}/suggestions`).then((r) => {
      setSuggestions(r.data);
      if (r.data.length === 0) setTab("categorize");
    });
  }, [txn.id, entityId]);

  const match = async (jeId) => {
    try { await client.post(`/entities/${entityId}/bank-transactions/${txn.id}/match`, { journal_entry_id: jeId }); toast.success("Matched to ledger"); onDone(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const categorize = async () => {
    if (!account) return toast.error("Pick a category account");
    try { await client.post(`/entities/${entityId}/bank-transactions/${txn.id}/categorize`, { account_id: account, description: desc }); toast.success("Categorised & posted to ledger"); onDone(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const [aiBusy, setAiBusy] = useState(false);
  const aiSuggest = async () => {
    setAiBusy(true);
    try {
      const { data } = await client.post(`/entities/${entityId}/bank-transactions/${txn.id}/ai-categorize`);
      setAccount(data.account_id);
      toast.success(`AI suggests ${data.label}`);
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setAiBusy(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-lg fade-up max-h-[90vh] overflow-auto" onClick={(e) => e.stopPropagation()} data-testid="reconcile-panel">
        <div className="px-6 py-4 border-b border-[#E4E4E7]">
          <h3 className="font-chivo font-bold text-lg tracking-tight">Reconcile — {zar(txn.amount)} {txn.direction === "in" ? "in" : "out"}</h3>
          <p className="text-xs text-[#52525B] mt-1">{txn.date} · {txn.description || "No description"}</p>
        </div>
        <div className="flex border-b border-[#E4E4E7]">
          <button onClick={() => setTab("match")} data-testid="tab-match" className={`flex-1 px-4 py-2.5 text-sm font-semibold ${tab === "match" ? "border-b-2" : "text-[#52525B]"}`} style={tab === "match" ? { borderColor: "var(--brand)", color: "var(--brand)" } : {}}><Sparkle size={14} className="inline mr-1" /> Suggested Matches ({suggestions.length})</button>
          <button onClick={() => setTab("categorize")} data-testid="tab-categorize" className={`flex-1 px-4 py-2.5 text-sm font-semibold ${tab === "categorize" ? "border-b-2" : "text-[#52525B]"}`} style={tab === "categorize" ? { borderColor: "var(--brand)", color: "var(--brand)" } : {}}>Categorise</button>
        </div>
        <div className="p-6">
          {tab === "match" ? (
            suggestions.length === 0 ? <div className="text-sm text-[#A1A1AA] text-center py-6">No ledger entries match this amount. Use Categorise to create one.</div>
            : <div className="space-y-2">{suggestions.map((s) => (
                <div key={s.journal_entry_id} className="flex items-center justify-between border border-[#E4E4E7] px-3 py-2.5">
                  <div><div className="text-sm font-medium font-mono-plex">{s.reference}</div><div className="text-xs text-[#52525B]">{s.date} · {s.narration || s.source_type}</div></div>
                  <button onClick={() => match(s.journal_entry_id)} data-testid={`match-je-${s.journal_entry_id}`} className="text-xs font-semibold text-white px-3 py-1.5" style={{ background: "var(--brand)" }}>Match</button>
                </div>
              ))}</div>
          ) : (
            <div className="space-y-4">
              {txn.suggested_account_name && (
                <div className="flex items-center gap-2 text-xs bg-[#EEF2FF] border border-[#C7D2FE] text-[#002FA7] px-3 py-2" data-testid="rule-suggestion-hint">
                  <Sparkle size={14} weight="fill" /> Rule suggests <span className="font-semibold">{txn.suggested_account_name}</span>
                </div>
              )}
              <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Category account</label>
                <div className="flex items-center gap-2 mt-1">
                  <select data-testid="categorize-account" value={account} onChange={(e) => setAccount(e.target.value)} className="flex-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                    <option value="">Select account…</option>
                    {glAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                  </select>
                  <button onClick={aiSuggest} disabled={aiBusy} data-testid="ai-categorize-btn" className="shrink-0 flex items-center gap-1 text-xs font-semibold px-3 py-2 border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] disabled:opacity-50">
                    <Sparkle size={13} weight="fill" /> {aiBusy ? "Thinking…" : "AI suggest"}
                  </button>
                </div>
              </div>
              <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Description</label><input data-testid="categorize-desc" value={desc} onChange={(e) => setDesc(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
              <button onClick={categorize} data-testid="categorize-submit" className="w-full text-sm font-semibold text-white py-2.5" style={{ background: "var(--brand)" }}>Create entry & reconcile</button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
