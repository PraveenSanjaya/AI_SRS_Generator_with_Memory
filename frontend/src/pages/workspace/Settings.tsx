import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { ErrorBanner, LoadState, Section, TextArea, TextInput } from "../../components/ui";
import { api } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { WsProps } from "../Workspace";

interface Member { user_id: string; email: string; name: string; role: string }

export default function Settings({ pid, project: p, role, canEdit, refreshProject }: WsProps) {
  const nav = useNavigate();
  const [name, setName] = useState(p.name);
  const [description, setDescription] = useState(p.description);
  const [goals, setGoals] = useState(p.goals);
  const [email, setEmail] = useState("");
  const [memberRole, setMemberRole] = useState("viewer");
  const [confirmName, setConfirmName] = useState("");
  const save = useAction();
  const mem = useAction();
  const danger = useAction();
  const members = useLoad(() => api.get<{ items: Member[] }>(`/api/projects/${pid}/members`), [pid]);
  const isOwner = role === "owner";

  return (
    <div className="space-y-8">
      <Section title="Project details">
        <form className="card space-y-3" onSubmit={async (e) => { e.preventDefault(); if (await save.run(() => api.patch(`/api/projects/${pid}`, { name, description, goals }))) await refreshProject(); }}>
          <TextInput label="Name" value={name} onChange={setName} required />
          <TextArea label="Description" value={description} onChange={setDescription} rows={2} />
          <TextArea label="Goals" value={goals} onChange={setGoals} rows={2} />
          {save.error && <ErrorBanner message={save.error} />}
          <button className="btn-primary" disabled={!canEdit || save.busy || !name.trim()} type="submit">Save</button>
        </form>
      </Section>

      <Section title="Members">
        <LoadState state={members}>
          {(d) => (
            <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
              {d.items.map((m) => (
                <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                  <span>{m.name} ({m.email}) — <strong>{m.role}</strong></span>
                  {isOwner && <button className="btn-secondary" disabled={mem.busy} onClick={async () => { if (await mem.run(() => api.del(`/api/projects/${pid}/members/${m.user_id}`))) await members.reload(); }}>Remove</button>}
                </li>
              ))}
            </ul>
          )}
        </LoadState>
        {isOwner && (
          <form className="card flex flex-wrap items-end gap-3" onSubmit={async (e) => { e.preventDefault(); if (await mem.run(() => api.put(`/api/projects/${pid}/members`, { email, role: memberRole }))) { setEmail(""); await members.reload(); } }}>
            <div className="min-w-[14rem] flex-1"><TextInput label="Member email" type="email" value={email} onChange={setEmail} hint="The person must have signed in once." /></div>
            <label className="text-sm font-medium">Role
              <select className="input mt-1" value={memberRole} onChange={(e) => setMemberRole(e.target.value)}><option>viewer</option><option>editor</option><option>owner</option></select>
            </label>
            <button className="btn-secondary" disabled={!email.trim() || mem.busy} type="submit">Add / update member</button>
          </form>
        )}
        {mem.error && <ErrorBanner message={mem.error} />}
      </Section>

      {isOwner && (
        <Section title="Archive and deletion">
          <div className="card space-y-3">
            <button className="btn-secondary" disabled={danger.busy} onClick={async () => { if (await danger.run(() => api.patch(`/api/projects/${pid}`, { archived: !p.archived }))) await refreshProject(); }}>
              {p.archived ? "Unarchive project" : "Archive project"}
            </button>
            <p className="text-xs text-slate-700">Deleting permanently removes sources, extracted text, embeddings, requirements, SRS versions and exports. An audit entry (no content) is kept. This cannot be undone.</p>
            <TextInput label={`Type the project name (“${p.name}”) to enable deletion`} value={confirmName} onChange={setConfirmName} />
            <button className="btn-danger" disabled={confirmName !== p.name || danger.busy} onClick={async () => { if (await danger.run(() => api.del(`/api/projects/${pid}`))) nav("/"); }}>
              Delete project permanently
            </button>
            {danger.error && <ErrorBanner message={danger.error} />}
          </div>
        </Section>
      )}
    </div>
  );
}
