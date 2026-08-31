import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Plus, UploadSimple, Bank, ArrowLeft, LinkSimple, Sparkle, ArrowsClockwise, Trash, Gear } from "@phosphor-icons/react";
import { toast } from "sonner";

export default function Banking() {
  const { activeEntityId, activeEntity } = useAuth();
  const [accounts, setAccounts] = useState([]);
  const [glAccounts, setGlAccounts] = useState([]);
  const [selected, setSelected] = useState(null);
  const [showAdd, setShowAdd] = useState(false);
  const [showRules, setShowRules] = useState(false);
  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/bank-accounts`).then((r) => setAccounts(r.data));
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } })
      .then((r) => setGlAccounts(r.data.filter((a) => a.account_subtype === "bank" || a.account_subtype === "cash")));
  };
  useEffect(load, [activeEntityId]);

  if (selected) return <Reconcile bank={selected} entityId={activeEntityId} onBack={() => { setSelected(null); load(); }} canEdit={canEdit} />;

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Banking</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Bank Accounts</h1>
          <p className="text-[#52525B] text-sm mt-1">{accounts.length} accounts · {activeEntity?.name}</p>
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

      {accounts.length === 0 ? (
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

  const load = () => client.get(`/entities/${entityId}/bank-rules`).then((r) => setRules(r.data));
  useEffect(() => {
    load();
    client.get(`/entities/${entityId}/accounts`, { params: { include_inactive: false } }).then((r) => setAccounts(r.data));
  }, [entityId]);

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

function Reconcile({ bank, entityId, onBack, canEdit }) {
  const [txns, setTxns] = useState([]);
  const [glAccounts, setGlAccounts] = useState([]);
  const [statusFilter, setStatusFilter] = useState("all");
  const [panel, setPanel] = useState(null); // txn being reconciled
  const fileRef = React.useRef(null);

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
    const text = await file.text();
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    const header = (lines[0] || "").toLowerCase();
    const hasHeader = header.includes("date") || header.includes("amount");
    const rows = (hasHeader ? lines.slice(1) : lines).map((line) => {
      const c = line.split(",").map((x) => x.trim().replace(/^"|"$/g, ""));
      return { date: c[0], description: c[1] || "", amount: parseFloat((c[2] || "0").replace(/[^0-9.-]/g, "")) || 0 };
    }).filter((r) => r.date && r.amount !== 0);
    if (rows.length === 0) return toast.error("No valid rows (expected: date, description, amount)");
    try {
      const { data } = await client.post(`/entities/${entityId}/bank-accounts/${bank.id}/import`, { rows });
      toast.success(`Imported ${data.imported} transactions`); load();
    } catch (err) { toast.error(formatApiErrorDetail(err.response?.data?.detail)); }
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
            <button onClick={() => fileRef.current?.click()} data-testid="import-bank-csv" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 text-white" style={{ background: "var(--brand)" }}><UploadSimple size={16} weight="bold" /> Import CSV</button>
          </div>
        )}
      </div>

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
                    : <button onClick={() => setPanel(t)} data-testid={`reconcile-${t.id}`} className="text-xs font-semibold flex items-center gap-1 ml-auto" style={{ color: "var(--brand)" }}><LinkSimple size={13} weight="bold" /> Reconcile</button>)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {panel && <ReconcilePanel txn={panel} entityId={entityId} glAccounts={glAccounts} onClose={() => setPanel(null)} onDone={() => { setPanel(null); load(); }} />}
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
                <select data-testid="categorize-account" value={account} onChange={(e) => setAccount(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
                  <option value="">Select account…</option>
                  {glAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                </select>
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
