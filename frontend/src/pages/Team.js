import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { formatApiErrorDetail } from "../api";
import {
  ArrowsClockwise,
  CaretDown,
  Crown,
  LockKeyOpen,
  MagnifyingGlass,
  ShieldCheck,
  Trash,
  UserPlus,
} from "@phosphor-icons/react";
import { toast } from "sonner";

const ROLES = ["owner", "admin", "accountant", "bookkeeper", "viewer"];

export default function Team() {
  const { entities, user } = useAuth();
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [invite, setInvite] = useState(false);
  const [savingAccess, setSavingAccess] = useState({});
  const [savingActions, setSavingActions] = useState({});
  const [expandedUserId, setExpandedUserId] = useState(null);
  const [searchTerm, setSearchTerm] = useState("");

  const isSuperAdmin = user?.is_super_admin === true;
  const manageable = isSuperAdmin
    ? entities
    : entities.filter((e) => ["owner", "admin"].includes(e.role));
  const filteredUsers = users.filter((member) => (
    `${member.full_name || ""} ${member.email || ""}`
      .toLowerCase()
      .includes(searchTerm.trim().toLowerCase())
  ));

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const response = await client.get("/team/users");
      setUsers(response.data);
      return true;
    } catch (e) {
      setError(formatApiErrorDetail(e.response?.data?.detail));
      return false;
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { load(); }, []);

  const changeRole = async (uid, entityId, role) => {
    const key = `${uid}-${entityId}`;
    setSavingAccess((current) => ({ ...current, [key]: true }));
    try {
      if (role === "none") { await client.delete("/team/roles", { params: { user_id: uid, entity_id: entityId } }); }
      else { await client.put("/team/roles", { user_id: uid, entity_id: entityId, role }); }
      const refreshed = await load();
      if (refreshed) toast.success("Access updated and saved");
      else toast.error("Access was saved, but the team list could not be refreshed");
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally {
      setSavingAccess((current) => {
        const next = { ...current };
        delete next[key];
        return next;
      });
    }
  };

  const unlockMember = async (member) => {
    setSavingActions((current) => ({ ...current, [member.id]: true }));
    try {
      await client.post("/team/users/unlock", { user_id: member.id });
      toast.success("Account unlocked");
      await load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
    } finally {
      setSavingActions((current) => {
        const next = { ...current };
        delete next[member.id];
        return next;
      });
    }
  };

  const resendInvitation = async (member) => {
    const roles = Object.entries(member.roles || {}).map(([entity_id, role]) => ({ entity_id, role }));
    if (roles.length === 0) return toast.error("Assign at least one entity role before resending");
    setSavingActions((current) => ({ ...current, [member.id]: true }));
    try {
      await client.post("/team/invite", {
        email: member.email,
        full_name: member.full_name,
        roles,
      });
      toast.success("Invitation resent");
      await load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally {
      setSavingActions((current) => {
        const next = { ...current };
        delete next[member.id];
        return next;
      });
    }
  };

  const deleteMember = async (member) => {
    const name = member.full_name || member.email;
    if (!window.confirm(`Delete ${name}'s account and all entity access? Historical transactions and audit records will be kept.`)) return;
    setSavingActions((current) => ({ ...current, [member.id]: true }));
    try {
      await client.delete(`/team/users/${member.id}`);
      toast.success("Member deleted");
      await load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally {
      setSavingActions((current) => {
        const next = { ...current };
        delete next[member.id];
        return next;
      });
    }
  };

  if (error) return <div className="p-8"><div className="bg-[#FEF2F2] border border-[#FECACA] text-[#E11D48] px-4 py-3 text-sm">{error}</div></div>;

  return (
    <div className="p-5 sm:p-8 max-w-7xl mx-auto">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Administration</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Team & Access</h1>
          <p className="text-[#52525B] text-sm mt-1 max-w-2xl">
            Manage your colleagues and choose which companies they can access. Role changes save automatically.
          </p>
        </div>
        {isSuperAdmin && (
          <button onClick={() => setInvite(true)} data-testid="invite-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <UserPlus size={16} weight="bold" /> Invite Colleague
          </button>
        )}
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
        <label className="relative block w-full sm:max-w-sm">
          <MagnifyingGlass size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#A1A1AA]" />
          <input
            data-testid="team-search"
            type="search"
            value={searchTerm}
            onChange={(event) => setSearchTerm(event.target.value)}
            placeholder="Search by name or email"
            aria-label="Search team members"
            className="w-full pl-9 pr-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
          />
        </label>
        <span className="text-xs text-[#71717A]">
          {filteredUsers.length} {filteredUsers.length === 1 ? "member" : "members"}
          {searchTerm.trim() ? " found" : ""}
        </span>
      </div>

      <div className="space-y-3">
        {loading ? (
          <div className="bg-white border border-[#E4E4E7] px-4 py-12 text-center text-sm text-[#71717A]">
            Loading team members…
          </div>
        ) : filteredUsers.length === 0 ? (
          <div className="bg-white border border-dashed border-[#D4D4D8] px-4 py-12 text-center">
            <p className="text-sm font-semibold text-[#27272A]">
              {users.length === 0 ? "No team members yet" : "No members match your search"}
            </p>
            <p className="text-xs text-[#71717A] mt-1">
              {users.length === 0
                ? "Invite a colleague to give them access to your companies."
                : "Try searching with a different name or email."}
            </p>
          </div>
        ) : filteredUsers.map((member) => {
          const memberRoles = member.roles || {};
          const assignedEntities = entities.filter((entity) => memberRoles[entity.id]);
          const roleSummary = [...new Set(assignedEntities.map((entity) => memberRoles[entity.id]))];
          const expanded = expandedUserId === member.id;
          const memberName = member.full_name || member.email;
          const hasOwnerRole = Object.values(memberRoles).includes("owner");
          const invitationPending = member.invitation_status === "pending";
          const invitationExpired = member.invitation_status === "expired";
          const privilegeLabel = member.is_super_admin ? "Super Admin" : hasOwnerRole ? "Owner" : "";
          const initials = memberName
            .split(/\s+/)
            .slice(0, 2)
            .map((part) => part.charAt(0))
            .join("")
            .toUpperCase();

          return (
            <article
              key={member.id}
              data-testid={`team-row-${member.id}`}
              className="bg-white border border-[#E4E4E7] transition-shadow hover:shadow-sm"
            >
              <div className="p-4 sm:p-5">
                <div className="flex flex-col lg:flex-row lg:items-center gap-4">
                  <div className="flex items-center gap-3 min-w-0 flex-1">
                    <div className="w-10 h-10 shrink-0 rounded-full bg-[#EEF2FF] text-[#002FA7] flex items-center justify-center text-sm font-bold">
                      {initials}
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-[#18181B] truncate">{memberName}</span>
                        {member.id === user?.id && (
                          <span className="text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 border border-[#002FA7] text-[#002FA7]">You</span>
                        )}
                        {privilegeLabel && (
                          <span
                            data-testid={`privilege-icon-${member.id}`}
                            role="img"
                            aria-label={privilegeLabel}
                            title={privilegeLabel}
                            className="inline-flex items-center justify-center w-5 h-5 text-[#009951]"
                          >
                            <Crown size={16} weight="fill" aria-hidden="true" />
                          </span>
                        )}
                        {invitationPending && (
                          <span className="text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 bg-[#FEF3C7] text-[#92400E]">Invitation pending</span>
                        )}
                        {invitationExpired && (
                          <span className="text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 bg-[#FEE2E2] text-[#B91C1C]">Invitation expired</span>
                        )}
                        {member.is_locked && (
                          <span className="text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 bg-[#FEE2E2] text-[#B91C1C]">Account locked</span>
                        )}
                      </div>
                      <div className="text-xs text-[#71717A] truncate">{member.email}</div>
                    </div>
                  </div>

                  <div className="lg:w-56 lg:border-l lg:border-[#F4F4F5] lg:pl-5">
                    <div className="text-[10px] uppercase tracking-wider font-semibold text-[#A1A1AA]">Company access</div>
                    <div className="text-xs text-[#52525B] mt-1">
                      {assignedEntities.length} {assignedEntities.length === 1 ? "company" : "companies"}
                      {roleSummary.length > 0 && ` · ${roleSummary.map((role) => role.charAt(0).toUpperCase() + role.slice(1)).join(", ")}`}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 lg:justify-end">
                    {member.is_locked && (
                      <button
                        type="button"
                        data-testid={`unlock-member-${member.id}`}
                        disabled={savingActions[member.id] === true}
                        onClick={() => unlockMember(member)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-2 text-xs font-semibold text-[#166534] border border-[#BBF7D0] hover:bg-[#F0FDF4] disabled:opacity-50"
                      >
                        <LockKeyOpen size={14} weight="bold" />
                        Unlock account
                      </button>
                    )}
                    {(invitationPending || invitationExpired) && (
                      <button
                        type="button"
                        data-testid={`resend-invite-${member.id}`}
                        disabled={savingActions[member.id] === true}
                        onClick={() => resendInvitation(member)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-2 text-xs font-semibold text-[#002FA7] border border-[#DCE3F5] hover:bg-[#F5F7FF] disabled:opacity-50"
                      >
                        <ArrowsClockwise size={14} weight="bold" />
                        Resend invite
                      </button>
                    )}
                    {member.id !== user?.id && (
                      <button
                        type="button"
                        data-testid={`delete-member-${member.id}`}
                        disabled={savingActions[member.id] === true}
                        onClick={() => deleteMember(member)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-2 text-xs font-semibold text-[#E11D48] border border-[#FECACA] hover:bg-[#FEF2F2] disabled:opacity-50"
                      >
                        <Trash size={14} weight="bold" />
                        Delete
                      </button>
                    )}
                    <button
                      type="button"
                      data-testid={`manage-access-${member.id}`}
                      aria-expanded={expanded}
                      aria-controls={`access-${member.id}`}
                      onClick={() => setExpandedUserId(expanded ? null : member.id)}
                      className="inline-flex items-center gap-1.5 px-2.5 py-2 text-xs font-semibold text-[#27272A] border border-[#E4E4E7] hover:bg-[#F8F9FA]"
                    >
                      {expanded ? "Hide access" : "Manage access"}
                      <CaretDown size={14} className={`transition-transform ${expanded ? "rotate-180" : ""}`} />
                    </button>
                  </div>
                </div>
              </div>

              {expanded && (
                <div id={`access-${member.id}`} className="border-t border-[#E4E4E7] bg-[#FAFAFA] px-4 py-4 sm:px-5">
                  <div className="flex flex-wrap items-start justify-between gap-2 mb-3">
                    <div>
                      <h2 className="text-sm font-semibold text-[#18181B]">Company permissions</h2>
                      <p className="text-xs text-[#71717A] mt-0.5">Choose a role for each company, or select “No access”.</p>
                    </div>
                    <span className="text-[10px] text-[#71717A]">Changes save automatically</span>
                  </div>
                  {entities.length === 0 ? (
                    <p className="text-xs text-[#71717A] py-3">No companies are available to manage.</p>
                  ) : (
                    <div className="grid sm:grid-cols-2 gap-2">
                      {entities.map((entity) => {
                        const canManage = isSuperAdmin || manageable.some((item) => item.id === entity.id);
                        const currentRole = memberRoles[entity.id] || "none";
                        const saving = savingAccess[`${member.id}-${entity.id}`] === true;
                        return (
                          <div key={entity.id} className="flex items-center justify-between gap-3 bg-white border border-[#E4E4E7] px-3 py-2.5">
                            <div className="min-w-0">
                              <div className="text-xs font-medium text-[#27272A] truncate">{entity.name}</div>
                              {!canManage && <div className="text-[10px] text-[#A1A1AA] mt-0.5">You can’t edit this company</div>}
                            </div>
                            <select
                              data-testid={`role-${member.id}-${entity.id}`}
                              aria-label={`${memberName} access for ${entity.name}`}
                              value={currentRole}
                              disabled={!canManage || saving}
                              aria-busy={saving}
                              onChange={(event) => changeRole(member.id, entity.id, event.target.value)}
                              className={`shrink-0 text-xs px-2 py-1.5 border capitalize ${currentRole === "none" ? "text-[#71717A] border-[#E4E4E7]" : "text-[#09090B] border-[#E4E4E7] bg-white"} ${canManage && !saving ? "focus-klein cursor-pointer" : "opacity-60 cursor-not-allowed"}`}
                            >
                              <option value="none">No access</option>
                              {ROLES.map((role) => <option key={role} value={role}>{role}</option>)}
                            </select>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </article>
          );
        })}
      </div>

      <div className="mt-5 flex items-start gap-2 border border-[#E4E4E7] bg-white px-4 py-3 text-xs text-[#52525B]">
        <ShieldCheck size={16} weight="bold" className="text-[#002FA7] shrink-0 mt-0.5" />
        <span>
          <b>Role guide:</b> Owner/Admin manage access and void entries · Accountant has full ledger access ·
          Bookkeeper can post entries and invoices · Viewer is read-only. You can only edit companies you own or administer.
        </span>
      </div>

      {invite && <InviteModal entities={manageable} onClose={() => setInvite(false)} onDone={() => { setInvite(false); load(); }} />}
    </div>
  );
}

function InviteModal({ entities, onClose, onDone }) {
  const [email, setEmail] = useState("");
  const [roles, setRoles] = useState({});
  const [saving, setSaving] = useState(false);
  const assignedCount = Object.values(roles).filter((role) => role && role !== "none").length;

  const submit = async (event) => {
    event.preventDefault();
    const roleList = Object.entries(roles).filter(([, r]) => r && r !== "none").map(([entity_id, role]) => ({ entity_id, role }));
    if (!email.trim()) return toast.error("Enter the colleague's email");
    if (roleList.length === 0) return toast.error("Assign at least one entity role");
    setSaving(true);
    try {
      await client.post("/team/invite", { email: email.trim(), roles: roleList });
      toast.success("Invitation email sent");
      onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <form
        onSubmit={submit}
        className="bg-white border border-[#E4E4E7] w-full max-w-2xl fade-up max-h-[90vh] overflow-hidden flex flex-col"
        onClick={(event) => event.stopPropagation()}
        data-testid="invite-modal"
      >
        <div className="px-5 sm:px-6 py-4 border-b border-[#E4E4E7]">
          <h3 className="font-chivo font-bold text-lg tracking-tight">Invite a colleague</h3>
          <p className="text-xs text-[#71717A] mt-1">Add their email, then choose the companies and role they need.</p>
        </div>
        <div className="p-5 sm:p-6 space-y-5 overflow-y-auto">
          <div>
            <label htmlFor="invite-email" className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Work email</label>
            <input
              id="invite-email"
              data-testid="invite-email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
              autoFocus
              placeholder="colleague@company.com"
              className="w-full mt-1.5 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
            />
            <p className="text-[11px] text-[#71717A] mt-1.5">
              They’ll receive a secure invite link, create a password, and verify their email.
            </p>
          </div>

          <section aria-labelledby="invite-access-heading">
            <div className="flex items-end justify-between gap-3 mb-2">
              <div>
                <h4 id="invite-access-heading" className="text-sm font-semibold text-[#18181B]">Company access</h4>
                <p className="text-xs text-[#71717A] mt-0.5">Choose “No access” for companies they don’t need.</p>
              </div>
              <span className="shrink-0 text-xs font-medium text-[#52525B]">
                {assignedCount} selected
              </span>
            </div>
            {entities.length === 0 ? (
              <div className="border border-dashed border-[#D4D4D8] px-4 py-6 text-center text-xs text-[#71717A]">
                You don’t have any companies available to assign.
              </div>
            ) : (
              <div className="grid sm:grid-cols-2 gap-2">
                {entities.map((entity) => (
                  <label key={entity.id} className="flex items-center justify-between gap-3 border border-[#E4E4E7] bg-[#FAFAFA] px-3 py-2.5">
                    <span className="text-xs font-medium text-[#27272A]">{entity.name}</span>
                    <select
                      data-testid={`invite-role-${entity.id}`}
                      aria-label={`Role for ${entity.name}`}
                      value={roles[entity.id] || "none"}
                      onChange={(event) => setRoles((current) => ({ ...current, [entity.id]: event.target.value }))}
                      className="max-w-[9rem] text-xs px-2 py-1.5 border border-[#E4E4E7] capitalize focus-klein"
                    >
                      <option value="none">No access</option>
                      {ROLES.map((role) => <option key={role} value={role}>{role}</option>)}
                    </select>
                  </label>
                ))}
              </div>
            )}
          </section>

          <div className="flex items-start gap-2 bg-[#F5F7FF] border border-[#DCE3F5] px-3 py-2.5 text-[11px] text-[#52525B]">
            <ShieldCheck size={15} weight="bold" className="text-[#002FA7] shrink-0 mt-0.5" />
            <span>
              Owner/Admin can manage access · Accountant has full ledger access · Bookkeeper can post entries and invoices · Viewer is read-only.
            </span>
          </div>
        </div>
        <div className="px-5 sm:px-6 py-4 border-t border-[#E4E4E7] flex flex-col-reverse sm:flex-row sm:items-center justify-between gap-3">
          <span className="text-[11px] text-[#71717A]">
            {assignedCount === 0 ? "Select at least one company to send an invite." : "The invite expires after 7 days."}
          </span>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
            <button type="submit" disabled={saving || assignedCount === 0} data-testid="invite-submit" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">
              {saving ? "Sending…" : "Send invitation"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
