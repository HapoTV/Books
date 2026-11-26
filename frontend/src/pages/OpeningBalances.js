import React, { useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Sparkle, Plus, Trash, FloppyDisk } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);

export default function OpeningBalances() {
  const { activeEntityId, activeEntity } = useAuth();
  const [accounts, setAccounts] = useState([]);
  const [asOf, setAsOf] = useState(today());
  const [rows, setRows] = useState([]);
  const [existing, setExisting] = useState(null);
  const [extracting, setExtracting] = useState(false);
  const [saving, setSaving] = useState(false);
  const fileRef = useRef(null);

  const canEdit = activeEntity && ["owner", "admin", "accountant"].includes(activeEntity.role);

  useEffect(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } }).then((r) => setAccounts(r.data));
    client.get(`/entities/${activeEntityId}/opening-balances`).then((r) => {
      setExisting(r.data && r.data.id ? r.data : null);
      if (r.data && r.data.lines) {
        setAsOf(r.data.date || today());
        setRows(r.data.lines.map((l) => ({ account_id: l.account_id, debit: l.debit || 0, credit: l.credit || 0 })));
      }
    });
  }, [activeEntityId]);

  const totalDr = rows.reduce((s, r) => s + (parseFloat(r.debit) || 0), 0);
  const totalCr = rows.reduce((s, r) => s + (parseFloat(r.credit) || 0), 0);
  const diff = totalDr - totalCr;
  const validRows = rows.filter((r) => r.account_id && ((parseFloat(r.debit) || 0) !== 0 || (parseFloat(r.credit) || 0) !== 0));

  const setRow = (i, patch) => setRows((rs) => rs.map((r, idx) => (idx === i ? { ...r, ...patch } : r)));
  const addRow = () => setRows((rs) => [...rs, { account_id: accounts[0]?.id || "", debit: 0, credit: 0 }]);
  const removeRow = (i) => setRows((rs) => rs.filter((_, idx) => idx !== i));

  const onPickPdf = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setExtracting(true);
    try {
      const form = new FormData();
      form.append("file", f);
      const r = await client.post(`/entities/${activeEntityId}/opening-balances/ai-extract`, form, { headers: { "Content-Type": "multipart/form-data" }, timeout: 120000 });
      if (r.data.as_of_date) setAsOf(r.data.as_of_date);
      const mapped = (r.data.rows || []).map((row) => ({
        account_id: row.matched_account_id || "",
        debit: row.debit || 0, credit: row.credit || 0,
        _name: row.account_name, _code: row.account_code, _unmatched: !row.matched_account_id,
      }));
      setRows(mapped);
      const unmatched = mapped.filter((m) => m._unmatched).length;
      toast.success(`Extracted ${mapped.length} lines${unmatched ? ` · ${unmatched} need an account` : " — all matched"}`);
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not read that PDF.");
    } finally {
      setExtracting(false);
    }
  };

  const save = async () => {
    if (validRows.length === 0) { toast.error("Add at least one account with a balance"); return; }
    setSaving(true);
    try {
      const r = await client.post(`/entities/${activeEntityId}/opening-balances`, {
        as_of_date: asOf,
        rows: validRows.map((v) => ({ account_id: v.account_id, debit: parseFloat(v.debit) || 0, credit: parseFloat(v.credit) || 0 })),
      });
      toast.success(`Opening balances posted — ${r.data.lines} lines`);
      setExisting({ id: "posted" });
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Setup</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Opening Balances</h1>
          <p className="text-[#52525B] text-sm mt-1">Import prior-year closing balances · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <div className="flex items-center gap-2">
            <input ref={fileRef} type="file" accept="application/pdf" className="hidden" onChange={onPickPdf} data-testid="ob-file-input" />
            <button onClick={() => fileRef.current?.click()} disabled={extracting} data-testid="ob-import-pdf" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] disabled:opacity-50">
              <Sparkle size={16} weight="fill" /> {extracting ? "Reading statement…" : "Import from PDF"}
            </button>
          </div>
        )}
      </div>

      {existing && <div className="mb-4 px-4 py-3 bg-[#EEF2FF] border border-[#002FA7]/30 text-sm text-[#002FA7]" data-testid="ob-existing-note">Opening balances already exist for this company. Saving again will replace them.</div>}

      <div className="mb-4 flex items-center gap-3">
        <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">As at date</label>
        <input data-testid="ob-as-of" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} className="px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" />
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7] bg-[#F8F9FA]">
              {["Account", "Debit", "Credit", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 1 || i === 2 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? <tr><td colSpan={4} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Import a prior-year statement PDF above, or add rows manually.</td></tr>
            : rows.map((r, i) => (
              <tr key={i} className="border-b border-[#F4F4F5]">
                <td className="px-4 py-2">
                  <select data-testid={`ob-account-${i}`} value={r.account_id} onChange={(e) => setRow(i, { account_id: e.target.value })} className={`w-full px-2 py-1.5 border text-sm focus-klein ${r._unmatched && !r.account_id ? "border-[#E11D48]" : "border-[#E4E4E7]"}`}>
                    <option value="">{r._name ? `⚠ ${r._name}${r._code ? ` (${r._code})` : ""} — pick account` : "Select account…"}</option>
                    {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                  </select>
                </td>
                <td className="px-4 py-2 w-36"><input type="number" step="0.01" value={r.debit} onChange={(e) => setRow(i, { debit: e.target.value })} className="w-full px-2 py-1.5 border border-[#E4E4E7] text-sm text-right focus-klein num" /></td>
                <td className="px-4 py-2 w-36"><input type="number" step="0.01" value={r.credit} onChange={(e) => setRow(i, { credit: e.target.value })} className="w-full px-2 py-1.5 border border-[#E4E4E7] text-sm text-right focus-klein num" /></td>
                <td className="px-4 py-2 w-8 text-right"><button onClick={() => removeRow(i)} className="p-1 text-[#E11D48] hover:bg-[#FEE2E2]"><Trash size={14} weight="bold" /></button></td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t-2 border-[#E4E4E7] font-bold text-sm">
              <td className="px-4 py-3 text-right">Totals</td>
              <td className="px-4 py-3 text-right tabular" data-testid="ob-total-debit">{zar(totalDr)}</td>
              <td className="px-4 py-3 text-right tabular" data-testid="ob-total-credit">{zar(totalCr)}</td>
              <td></td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div className="mt-4 flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-4">
          <button onClick={addRow} data-testid="ob-add-row" className="flex items-center gap-1 text-sm font-semibold text-[#002FA7] hover:underline"><Plus size={14} weight="bold" /> Add row</button>
          {Math.abs(diff) > 0.009 && <span className="text-xs text-[#D97706]" data-testid="ob-diff-note">Out of balance by {zar(Math.abs(diff))} — the difference will post to Retained Earnings.</span>}
          {Math.abs(diff) <= 0.009 && rows.length > 0 && <span className="text-xs text-[#009951]">Balanced ✓</span>}
        </div>
        {canEdit && (
          <div className="flex items-center gap-3">
            {!validRows.length && <span className="text-xs text-[#A1A1AA]" data-testid="ob-save-hint">Add a non-zero balance to enable posting.</span>}
            <button onClick={save} disabled={saving || !validRows.length} data-testid="ob-save" className="flex items-center gap-1.5 text-sm font-semibold px-5 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">
              <FloppyDisk size={16} weight="bold" /> {saving ? "Posting…" : "Post Opening Balances"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
