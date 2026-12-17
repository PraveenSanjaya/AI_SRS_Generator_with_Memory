import { useState } from "react";

import { Badge, EmptyState, ErrorBanner, LoadState, Section, StatusBadge, TextArea, TextInput } from "../../components/ui";
import { api } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { Decision } from "../../lib/types";
import type { WsProps } from "../Workspace";

interface MemoryData {
  summary: { scope: string[]; actors: string[]; constraints: string[]; decisions: string[]; open_issues: string[] };
  summary_generated_at: string;
  decisions: Decision[];
  approved_requirements: { display_id: string; title: string; type: string }[];
  open_issues: { question: string; critical: boolean; status: string }[];
}

function List({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="card">
      <h3 className="font-medium">{title}</h3>
      {items.length === 0 ? <p className="text-sm text-slate-600">Nothing confirmed yet.</p> : <ul className="mt-1 list-disc pl-5 text-sm">{items.map((i, k) => <li key={k}>{i}</li>)}</ul>}
    </div>
  );
}

function DecisionRow({ d, pid, canEdit, onChanged }: { d: Decision; pid: string; canEdit: boolean; onChanged: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [statement, setStatement] = useState(d.statement);
  const act = useAction();
  const base = `/api/projects/${pid}/decisions/${d.id}`;
  const go = async (fn: () => Promise<unknown>) => {
    if (await act.run(fn)) {
      setEditing(false);
      await onChanged();
    }
  };
  return (
    <li className={`card space-y-2 ${d.status === "superseded" ? "opacity-70" : ""}`} data-testid={`decision-${d.display_id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span><span className="font-mono font-semibold">{d.display_id}</span> <Badge>{d.category}</Badge></span>
        <span className="flex gap-1">
          <StatusBadge status={d.approval_state} />
          <StatusBadge status={d.status} />
          <Badge tone="blue">{d.provenance.replace("_", " ")}</Badge>
        </span>
      </div>
      {editing ? <TextArea label="Statement" value={statement} onChange={setStatement} rows={2} /> : <p className="text-sm">{d.statement}</p>}
      <p className="text-xs text-slate-600">Revision {d.revision}</p>
      {act.error && <ErrorBanner message={act.error} />}
      {canEdit && d.status === "active" && (
        <div className="flex flex-wrap gap-2">
          {editing ? (
            <>
              <button className="btn-primary" disabled={act.busy || !statement.trim()} onClick={() => void go(() => api.patch(base, { statement }))}>Save correction</button>
              <button className="btn-secondary" onClick={() => setEditing(false)}>Cancel</button>
              <button className="btn-secondary" disabled={act.busy || !statement.trim() || statement === d.statement} onClick={() => void go(() => api.post(`${base}/supersede`, { statement }))}>Supersede with new decision</button>
            </>
          ) : (
            <>
              {d.approval_state !== "approved" && <button className="btn-primary" disabled={act.busy} onClick={() => void go(() => api.post(`${base}/approval`, { state: "approved" }))}>Approve</button>}
              <button className="btn-secondary" onClick={() => setEditing(true)}>Correct / supersede</button>
            </>
          )}
        </div>
      )}
    </li>
  );
}

export default function Memory({ pid, canEdit, refreshProject }: WsProps) {
  const mem = useLoad(() => api.get<MemoryData>(`/api/projects/${pid}/memory`), [pid]);
  const [topic, setTopic] = useState("");
  const [statement, setStatement] = useState("");
  const [query, setQuery] = useState("");
  const add = useAction();
  const search = useAction();
  const [hits, setHits] = useState<{ chunk_id: string; source_title: string; location: string; text: string; matched_by: string[] }[] | null>(null);
  const changed = async () => {
    await Promise.all([mem.reload(), refreshProject()]);
  };
  return (
    <div className="space-y-8">
      <LoadState state={mem}>
        {(m) => (
          <>
            <Section title="Confirmed project memory">
              <p className="text-xs text-slate-600">This summary is <strong>derived</strong> from approved requirements and decisions (generated {new Date(m.summary_generated_at).toLocaleString()}). The records below are authoritative.</p>
              <div className="grid gap-4 md:grid-cols-2">
                <List title="Confirmed scope" items={m.summary.scope} />
                <List title="Actors" items={m.summary.actors} />
                <List title="Constraints" items={m.summary.constraints} />
                <List title="Decisions" items={m.summary.decisions} />
                <List title="Open issues" items={m.open_issues.map((o) => `${o.critical ? "[critical] " : ""}${o.question} (${o.status})`)} />
              </div>
            </Section>
            <Section title="Decision history">
              {m.decisions.length === 0 ? <EmptyState title="No decisions recorded">Answering clarification questions records decisions here.</EmptyState> : (
                <ul className="space-y-3">{m.decisions.map((d) => <DecisionRow key={d.id} d={d} pid={pid} canEdit={canEdit} onChanged={changed} />)}</ul>
              )}
            </Section>
          </>
        )}
      </LoadState>
      {canEdit && (
        <Section title="Record a decision">
          <form className="card space-y-3" onSubmit={async (e) => { e.preventDefault(); if (await add.run(() => api.post(`/api/projects/${pid}/decisions`, { topic, statement, category: "decision" }))) { setTopic(""); setStatement(""); await changed(); } }}>
            <TextInput label="Topic" value={topic} onChange={setTopic} required />
            <TextArea label="Decision statement" value={statement} onChange={setStatement} rows={2} />
            {add.error && <ErrorBanner message={add.error} />}
            <button className="btn-primary" disabled={add.busy || !topic.trim() || !statement.trim()} type="submit">Add as proposed</button>
          </form>
        </Section>
      )}
      <Section title="Search sources">
        <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); const r = await search.run(() => api.get<{ items: typeof hits }>(`/api/projects/${pid}/search?q=${encodeURIComponent(query)}`)); if (r) setHits(r.items); }}>
          <div className="flex-1"><label htmlFor="mem-q" className="sr-only">Search source passages</label><input id="mem-q" className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Keyword, question, or requirement ID like FR-001" /></div>
          <button className="btn-secondary" disabled={!query.trim() || search.busy} type="submit">Search</button>
        </form>
        {search.error && <ErrorBanner message={search.error} />}
        {hits && (hits.length === 0 ? <EmptyState title="No matching passages" /> : (
          <ul className="space-y-2">{hits.map((h) => <li key={h.chunk_id} className="card text-sm"><p className="text-xs text-slate-600">{h.source_title} · {h.location} · {h.matched_by.join(", ")}</p><p>{h.text}</p></li>)}</ul>
        ))}
      </Section>
    </div>
  );
}
