"use client";

import React, { useEffect, useState } from "react";
import { Copy, Mail, UserPlus } from "lucide-react";
import { apiGet, apiPost, apiRequest } from "@/lib/api";
import { cn } from "@/lib/utils";
import { API, Avatar, Btn, ConfirmBtn, Dialog, Notice, ROLE_LABEL, inputCls } from "./shared";

/** Run one request at a time, keeping its error for display. */
function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (fn) => {
    setBusy(true);
    setError("");
    try {
      return await fn();
    } catch (e) {
      setError(e.message || "Something went wrong. Please try again.");
      return undefined;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

/** Searchable list of TradePulsar users (existing /api/subbrokers endpoint). */
function PeoplePicker({ selected = [], hidden = [], onPick, disabled }) {
  const [people, setPeople] = useState(null);
  const [failed, setFailed] = useState(false);
  const [q, setQ] = useState("");
  useEffect(() => {
    let live = true;
    apiGet("/api/subbrokers")
      .then((d) => live && setPeople(Array.isArray(d) ? d.map((p) => ({ ...p, id: Number(p.id) })) : []))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);
  const term = q.trim().toLowerCase();
  const shown = (people || []).filter(
    (p) => !hidden.includes(p.id) && (!term || p.name.toLowerCase().includes(term) || p.email.toLowerCase().includes(term))
  );
  return (
    <div className="space-y-2">
      <input className={inputCls} placeholder="Search by name or email" aria-label="Search people" value={q} onChange={(e) => setQ(e.target.value)} />
      {failed && <Notice>Could not load people. Close this window and try again.</Notice>}
      {!people && !failed && <p className="text-xs text-muted-foreground font-semibold">Loading people…</p>}
      {people && !shown.length && <p className="text-xs text-muted-foreground font-semibold">No one found.</p>}
      <ul className="max-h-52 overflow-y-auto space-y-1">
        {shown.slice(0, 100).map((p) => {
          const on = selected.includes(p.id);
          return (
            <li key={p.id}>
              <button
                type="button"
                disabled={disabled}
                aria-pressed={on}
                onClick={() => onPick(p)}
                className={cn(
                  "w-full flex items-center gap-2.5 p-2 rounded-xl border text-left cursor-pointer disabled:opacity-50",
                  on ? "border-indigo-500 bg-indigo-500/10" : "border-transparent hover:bg-secondary"
                )}
              >
                <Avatar name={p.name} small />
                <span className="min-w-0 flex-1">
                  <span className="block text-xs font-bold truncate">{p.name}</span>
                  <span className="block text-[11px] text-muted-foreground truncate">{p.email}</span>
                </span>
                {on && <span className="text-[11px] font-bold text-indigo-600 dark:text-indigo-300">Selected</span>}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function NewChatDialog({ onClose, onOpen }) {
  const { busy, error, run } = useAction();
  return (
    <Dialog title="Private chat" onClose={onClose}>
      <p className="text-xs text-muted-foreground font-medium">Only you and the person you pick can see this chat.</p>
      <Notice>{error}</Notice>
      <PeoplePicker
        disabled={busy}
        onPick={async (p) => {
          const r = await run(() => apiPost(`${API}/direct`, { user_id: p.id }));
          if (r) onOpen(r.id);
        }}
      />
    </Dialog>
  );
}

export function NewGroupDialog({ onClose, onOpen }) {
  const { busy, error, run } = useAction();
  const [name, setName] = useState("");
  const [ids, setIds] = useState([]);
  const submit = async (e) => {
    e.preventDefault();
    const r = await run(() => apiPost(`${API}/groups`, { name, member_ids: ids }));
    if (r) onOpen(r.id);
  };
  return (
    <Dialog title="New group" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <label className="block space-y-1.5 text-xs font-bold">
          <span>Group name</span>
          <input className={inputCls} value={name} maxLength={60} required onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="space-y-1.5">
          <p className="text-xs font-bold">Add members {ids.length > 0 && `(${ids.length})`}</p>
          <PeoplePicker
            selected={ids}
            onPick={(p) => setIds((v) => (v.includes(p.id) ? v.filter((x) => x !== p.id) : [...v, p.id]))}
          />
          <p className="text-[11px] text-muted-foreground font-medium">
            You can also invite people by email after creating the group.
          </p>
        </div>
        <Notice>{error}</Notice>
        <Btn type="submit" disabled={busy || !name.trim()} className="w-full">
          {busy ? "Creating…" : "Create group"}
        </Btn>
      </form>
    </Dialog>
  );
}

export function JoinDialog({ initialCode = "", onClose, onOpen }) {
  const { busy, error, run } = useAction();
  const [code, setCode] = useState(initialCode);
  const submit = async (e) => {
    e.preventDefault();
    const clean = code.includes("invite=") ? code.split("invite=")[1].trim() : code.trim();
    const r = await run(() => apiPost(`${API}/join`, { code: clean }));
    if (r) onOpen(r.room_id);
  };
  return (
    <Dialog title="Join a group" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <label className="block space-y-1.5 text-xs font-bold">
          <span>Invitation code or link</span>
          <input className={inputCls} value={code} required autoComplete="off" onChange={(e) => setCode(e.target.value)} />
        </label>
        <p className="text-[11px] text-muted-foreground font-medium">
          You must be signed in with the email address that was invited.
        </p>
        <Notice>{error}</Notice>
        <Btn type="submit" disabled={busy || code.trim().length < 8} className="w-full">
          {busy ? "Joining…" : "Join group"}
        </Btn>
      </form>
    </Dialog>
  );
}

function RoleSelect({ value, onChange, allowAdmin, disabled, label }) {
  return (
    <select
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
      className="bg-secondary border border-border rounded-lg px-2 py-1.5 text-[11px] font-bold text-foreground cursor-pointer"
    >
      {allowAdmin && <option value="admin">Admin</option>}
      <option value="member">Member</option>
      <option value="viewer">View only</option>
    </select>
  );
}

function InviteForm({ roomId, allowAdmin, onSent }) {
  const { busy, error, run } = useAction();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("member");
  const [sent, setSent] = useState(null);
  const [copied, setCopied] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setSent(null);
    setCopied(false);
    const r = await run(() => apiPost(`${API}/rooms/${roomId}/invites`, { email: email.trim(), role }));
    if (r) {
      setSent(r);
      setEmail("");
      onSent();
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(sent.link);
      setCopied(true);
    } catch {
      setCopied(false); // the link is shown below, so it can be copied by hand
    }
  };
  return (
    <form onSubmit={submit} className="space-y-2">
      <div className="flex gap-2">
        <input
          type="email"
          required
          className={inputCls}
          placeholder="name@example.com"
          aria-label="Email to invite"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <RoleSelect label="Role for the invited person" value={role} onChange={setRole} allowAdmin={allowAdmin} />
        <Btn type="submit" disabled={busy || !email.trim()}>
          <Mail className="h-3.5 w-3.5" />
          {busy ? "Sending…" : "Invite"}
        </Btn>
      </div>
      <Notice>{error}</Notice>
      {sent && (
        <div className="space-y-2">
          <Notice tone={sent.email_sent ? "ok" : "error"}>
            {sent.email_sent
              ? `Invitation emailed to ${sent.email}. It works for 7 days.`
              : `The invitation is ready, but the email could not be sent. Send this link to ${sent.email} yourself.`}
          </Notice>
          <div className="flex gap-2">
            <input readOnly aria-label="Invitation link" className={inputCls} value={sent.link} onFocus={(e) => e.target.select()} />
            <Btn kind="soft" onClick={copy}>
              <Copy className="h-3.5 w-3.5" />
              {copied ? "Copied" : "Copy"}
            </Btn>
          </div>
        </div>
      )}
    </form>
  );
}

export function MembersDialog({ room, onClose, onChanged, onLeft }) {
  const { busy, error, run } = useAction();
  const perms = room.permissions;
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState(room.name);
  const base = `${API}/rooms/${room.id}`;

  useEffect(() => {
    let live = true;
    apiGet(`${API}/rooms/${room.id}/members`)
      .then((d) => live && setData(d))
      .catch(() => live && setData({ members: [], invites: [], failed: true }));
    return () => {
      live = false;
    };
  }, [room.id, version]);

  const act = async (method, path, body) => {
    const r = await run(() => apiRequest(`${base}${path}`, { method, body }));
    if (r) {
      setVersion((v) => v + 1);
      onChanged();
    }
    return r;
  };
  const leave = async (path) => {
    if (await run(() => apiRequest(`${base}${path}`, { method: "DELETE" }))) onLeft();
  };
  const me = data?.members.find((m) => m.is_me);

  return (
    <Dialog title={`${room.name} – members`} onClose={onClose}>
      <Notice>{error || (data?.failed ? "Could not load members. Please try again." : "")}</Notice>

      {perms.can_manage && (
        <section className="space-y-2">
          <h4 className="text-xs font-extrabold">Invite by email</h4>
          <InviteForm roomId={room.id} allowAdmin={perms.can_set_admin} onSent={() => setVersion((v) => v + 1)} />
          <Btn kind="soft" className="w-full" aria-expanded={adding} onClick={() => setAdding((v) => !v)}>
            <UserPlus className="h-3.5 w-3.5" />
            Add an existing user
          </Btn>
          {adding && (
            <PeoplePicker
              disabled={busy}
              hidden={(data?.members || []).map((m) => m.user_id)}
              onPick={(p) => act("POST", "/members", { user_id: p.id, role: "member" })}
            />
          )}
          <p className="text-[11px] text-muted-foreground font-medium">New members can also see trades shared earlier.</p>
        </section>
      )}

      <section className="space-y-1">
        <h4 className="text-xs font-extrabold">Members {data && `(${data.members.length})`}</h4>
        {!data && <p className="text-xs text-muted-foreground font-semibold">Loading members…</p>}
        <ul className="divide-y divide-border">
          {data?.members.map((m) => (
            <li key={m.user_id} className="flex items-center gap-2.5 py-2">
              <Avatar name={m.name} small />
              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold truncate">
                  {m.name}
                  {m.is_me && " (you)"}
                </p>
                {m.email && <p className="text-[11px] text-muted-foreground truncate">{m.email}</p>}
              </div>
              {m.can_edit ? (
                <>
                  <RoleSelect
                    label={`Role of ${m.name}`}
                    value={m.role}
                    disabled={busy}
                    allowAdmin={perms.can_set_admin}
                    onChange={(role) => act("PATCH", `/members/${m.user_id}`, { role })}
                  />
                  <ConfirmBtn
                    className="px-2.5 py-1.5 text-[11px]"
                    disabled={busy}
                    confirmText="Confirm"
                    aria-label={`Remove ${m.name}`}
                    onConfirm={() => act("DELETE", `/members/${m.user_id}`)}
                  >
                    Remove
                  </ConfirmBtn>
                </>
              ) : (
                <span className="text-[11px] font-bold text-muted-foreground">{ROLE_LABEL[m.role]}</span>
              )}
            </li>
          ))}
        </ul>
      </section>

      {data?.invites.length > 0 && (
        <section className="space-y-1">
          <h4 className="text-xs font-extrabold">Waiting to join</h4>
          <ul className="divide-y divide-border">
            {data.invites.map((i) => (
              <li key={i.id} className="flex items-center gap-2 py-2">
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-bold truncate">{i.email}</p>
                  <p className="text-[11px] text-muted-foreground">{ROLE_LABEL[i.role]}</p>
                </div>
                <Btn kind="soft" className="px-2.5 py-1.5 text-[11px]" disabled={busy} onClick={() => act("DELETE", `/invites/${i.id}`)}>
                  Cancel invite
                </Btn>
              </li>
            ))}
          </ul>
        </section>
      )}

      {perms.can_manage && (
        <form
          className="space-y-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            act("PATCH", "", { name });
          }}
        >
          <label htmlFor="ts-rename" className="block text-xs font-extrabold">
            Group name
          </label>
          <div className="flex gap-2">
            <input id="ts-rename" className={inputCls} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
            <Btn kind="soft" type="submit" disabled={busy || !name.trim() || name.trim() === room.name}>
              Save
            </Btn>
          </div>
        </form>
      )}

      {perms.can_leave && me && (
        <ConfirmBtn className="w-full" disabled={busy} confirmText="Tap again to leave" onConfirm={() => leave(`/members/${me.user_id}`)}>
          Leave group
        </ConfirmBtn>
      )}
      {perms.can_close && (
        <ConfirmBtn className="w-full" disabled={busy} confirmText="Tap again to close it for everyone" onConfirm={() => leave("")}>
          Close group
        </ConfirmBtn>
      )}
    </Dialog>
  );
}
