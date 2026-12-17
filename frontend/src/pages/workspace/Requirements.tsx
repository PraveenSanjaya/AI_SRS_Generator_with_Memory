import { useState } from "react";

import { Badge, EmptyState, ErrorBanner, LoadState, Section, StatusBadge, TextArea, TextInput } from "../../components/ui";
import { api } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { ConflictItem, Requirement } from "../../lib/types";
import type { WsProps } from "../Workspace";

const STATUSES = ["draft", "needs_clarification", "approved", "rejected", "superseded"];
const TYPES = ["functional", "non_functional", "interface", "data", "constraint"];

export function RequirementCard({ r, pid, canEdit, onChanged }: { r: Requirement; pid: string; canEdit: boolean; onChanged: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(r.title);
  const [description, setDescription] = useState(r.description);
  const [criteria, setCriteria] = useState(r.acceptance_criteria.join("\n"));
  const [priority, setPriority] = useState(r.priority);
  const [titleTouched, setTitleTouched] = useState(false);
  const act = useAction();
  const base = `/api/projects/${pid}/requirements/${r.id}`;
  const revs = useLoad(() => (open ? api.get<{ items: { revision: number; change_note: string; created_at: string }[] }>(`${base}/revisions`) : Promise.resolve(null)), [open, r.revision]);

  const save = async () => {
    setTitleTouched(true);
    if (title.trim().length < 3) return;
    const ok = await act.run(() =>
      api.patch(base, { title: title.trim(), description, priority, acceptance_criteria: criteria.split("\n").map((c) => c.trim()).filter(Boolean), change_note: "Edited in UI" }),
    );
    if (ok) {
      setEditing(false);
      await onChanged();
    }
  };
  const post = async (path: string, body?: unknown) => {
    const ok = await act.run(() => api.post(`${base}/${path}`, body));
    if (ok) await onChanged();
  };
  const closed = r.status === "rejected" || r.status === "superseded";

  return (
    <li className="card space-y-2" data-testid={`req-${r.display_id}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <span className="font-mono text-sm font-semibold">{r.display_id}</span> <span className="font-medium">{r.title}</span>
        </div>
        <div className="flex flex-wrap gap-1">
          <StatusBadge status={r.status} />
          <Badge>{r.type.replace("_", " ")}</Badge>
          <Badge tone={r.priority === "high" ? "red" : "slate"}>{r.priority}</Badge>
          {r.origin === "ai_suggestion" && <Badge tone="purple">AI suggestion</Badge>}
          {r.origin === "source_statement" && <Badge tone="blue">From source</Badge>}
          {r.open_conflicts > 0 && <Badge tone="red">conflict</Badge>}
        </div>
      </div>
      {!editing ? (
        <p className="text-sm text-slate-800">{r.description}</p>
      ) : (
        <div className="space-y-2">
          <TextInput label="Title" value={title} onChange={setTitle} required />
          {titleTouched && title.trim().length < 3 && <p role="alert" className="text-sm text-red-700">Title must be at least 3 characters.</p>}
          <TextArea label="Description" value={description} onChange={setDescription} rows={3} />
          <TextArea label="Acceptance criteria (one per line)" value={criteria} onChange={setCriteria} rows={3} />
          <label className="block text-sm font-medium">
            Priority
            <select className="input mt-1" value={priority} onChange={(e) => setPriority(e.target.value)}>
              {["high", "medium", "low"].map((p) => <option key={p}>{p}</option>)}
            </select>
          </label>
          <div className="flex gap-2">
            <button className="btn-primary" disabled={act.busy} onClick={() => void save()}>Save changes</button>
            <button className="btn-secondary" onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </div>
      )}
      {r.actors.length > 0 && <p className="text-xs text-slate-700">Actors: {r.actors.join(", ")}</p>}
      {r.acceptance_criteria.length > 0 && !editing && (
        <div className="text-sm">
          <p className="font-medium">Acceptance criteria</p>
          <ul className="list-disc pl-5">{r.acceptance_criteria.map((c, i) => <li key={i}>{c}</li>)}</ul>
        </div>
      )}
      {r.assumptions.length > 0 && <p className="text-xs text-purple-900">Assumption: {r.assumptions.join(" ")}</p>}
      <div className="text-sm">
        <p className="font-medium">Source evidence</p>
        {r.evidence.length === 0 ? (
          <p className="text-slate-700">None — this requirement is not backed by a source statement.</p>
        ) : (
          <ul className="space-y-1">
            {r.evidence.map((e, i) => (
              <li key={i} className="rounded bg-slate-50 p-2">
                <span className="text-xs text-slate-600">{e.source_title} · {e.location}</span>
                <blockquote className="border-l-2 border-slate-300 pl-2 italic">“{e.quote}”</blockquote>
              </li>
            ))}
          </ul>
        )}
      </div>
      {act.error && <ErrorBanner message={act.error} />}
      <div className="flex flex-wrap gap-2 pt-1">
        {canEdit && !closed && !editing && (
          <>
            {r.status !== "approved" && <button className="btn-primary" disabled={act.busy} onClick={() => void post("approve")}>Approve</button>}
            <button className="btn-secondary" onClick={() => setEditing(true)}>Edit</button>
            <button className="btn-secondary" disabled={act.busy} onClick={() => void post("reject", { reason: "Rejected in review" })}>Reject</button>
            <button className="btn-secondary" disabled={act.busy} onClick={() => void post("supersede", {})}>Mark superseded</button>
          </>
        )}
        <button className="btn-secondary" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? "Hide" : "Show"} revision history (r{r.revision})
        </button>
      </div>
      {open && (
        <LoadState state={revs}>
          {(d) =>
            d && (
              <ol className="space-y-1 text-xs text-slate-700">
                {d.items.map((v) => (
                  <li key={v.revision}>r{v.revision} · {v.change_note || "—"} · {new Date(v.created_at).toLocaleString()}</li>
                ))}
              </ol>
            )
          }
        </LoadState>
      )}
    </li>
  );
}

export function ConflictPanel({ pid, canEdit, onChanged }: { pid: string; canEdit: boolean; onChanged: () => Promise<void> }) {
  const conflicts = useLoad(() => api.get<{ items: ConflictItem[] }>(`/api/projects/${pid}/conflicts?status=open`), [pid]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const act = useAction();
  const resolve = async (c: ConflictItem, resolution: string) => {
    const ok = await act.run(() => api.post(`/api/projects/${pid}/conflicts/${c.id}/resolve`, { resolution, note: notes[c.id] ?? "" }));
    if (ok) await Promise.all([conflicts.reload(), onChanged()]);
  };
  if (!conflicts.data || conflicts.data.items.length === 0) return null;
  return (
    <Section title={`Conflicts to review (${conflicts.data.items.length})`}>
      {act.error && <ErrorBanner message={act.error} />}
      <ul className="space-y-3">
        {conflicts.data.items.map((c) => (
          <li key={c.id} className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm" data-testid="conflict">
            <p className="font-medium"><Badge tone="red">{c.kind.replace("_", " ")}</Badge> {c.summary}</p>
            <p className="mt-1"><strong>Left:</strong> {c.left_label}</p>
            <p><strong>Right:</strong> {c.right_label}</p>
            {canEdit && (
              <div className="mt-2 space-y-2">
                <TextInput label="Resolution note" value={notes[c.id] ?? ""} onChange={(v) => setNotes({ ...notes, [c.id]: v })} />
                <div className="flex flex-wrap gap-2">
                  <button className="btn-secondary" disabled={act.busy} onClick={() => void resolve(c, "keep_left")}>Keep left</button>
                  <button className="btn-secondary" disabled={act.busy} onClick={() => void resolve(c, "keep_right")}>Keep right</button>
                  <button className="btn-secondary" disabled={act.busy} onClick={() => void resolve(c, "keep_both")}>Keep both</button>
                  <button className="btn-secondary" disabled={act.busy || !(notes[c.id] ?? "").trim()} onClick={() => void resolve(c, "merge")}>Merge (note required)</button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

export default function Requirements({ pid, canEdit, refreshProject }: WsProps) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [type, setType] = useState("");
  const list = useLoad(() => api.get<{ items: Requirement[]; total: number }>(`/api/projects/${pid}/requirements?q=${encodeURIComponent(q)}&status=${status}&type=${type}&limit=200`), [pid, q, status, type]);
  const changed = async () => {
    await Promise.all([list.reload(), refreshProject()]);
  };

  return (
    <div className="space-y-6">
      <ConflictPanel pid={pid} canEdit={canEdit} onChanged={changed} />
      <Section title="Requirements">
        <div className="flex flex-wrap gap-3">
          <div className="min-w-[14rem] flex-1">
            <label htmlFor="req-search" className="sr-only">Search requirements</label>
            <input id="req-search" className="input" placeholder="Search by ID, title or text" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <label className="text-sm">
            <span className="sr-only">Filter by status</span>
            <select aria-label="Filter by status" className="input" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All statuses</option>
              {STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <span className="sr-only">Filter by type</span>
            <select aria-label="Filter by type" className="input" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All types</option>
              {TYPES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
            </select>
          </label>
        </div>
        <LoadState
          state={list}
          isEmpty={(d) => d.items.length === 0}
          empty={<EmptyState title={q || status || type ? "No requirements match these filters" : "No requirements yet"}>Add and process a source to extract candidate requirements.</EmptyState>}
        >
          {(d) => (
            <ul className="space-y-3">
              {d.items.map((r) => <RequirementCard key={r.id} r={r} pid={pid} canEdit={canEdit} onChanged={changed} />)}
            </ul>
          )}
        </LoadState>
      </Section>
    </div>
  );
}
