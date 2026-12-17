import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { EmptyState, ErrorBanner, LoadState, Section, StatusBadge, TextArea, TextInput } from "../components/ui";
import { api } from "../lib/api";
import { useAction, useLoad } from "../lib/hooks";
import type { Project } from "../lib/types";

export function NewProjectForm({ onCreated }: { onCreated: (p: Project) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [goals, setGoals] = useState("");
  const [touched, setTouched] = useState(false);
  const { busy, error, run } = useAction();
  const nameError = touched && !name.trim() ? "Project name is required." : null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (!name.trim()) return;
    const p = await run(() => api.post<Project>("/api/projects", { name: name.trim(), description, goals }));
    if (p) onCreated(p);
  };
  return (
    <form onSubmit={submit} noValidate className="card space-y-3" aria-label="Create project">
      <TextInput label="Project name" value={name} onChange={setName} required />
      {nameError && <p role="alert" className="text-sm text-red-700">{nameError}</p>}
      <TextArea label="Description" value={description} onChange={setDescription} rows={2} />
      <TextArea label="Goals" value={goals} onChange={setGoals} rows={2} hint="What should this product achieve? The AI uses this as context." />
      {error && <ErrorBanner message={error} />}
      <button className="btn-primary" type="submit" disabled={busy}>
        {busy ? "Creating…" : "Create project"}
      </button>
    </form>
  );
}

export default function Dashboard() {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [archived, setArchived] = useState(false);
  const [creating, setCreating] = useState(false);
  const list = useLoad(() => api.get<{ items: Project[]; total: number }>(`/api/projects?q=${encodeURIComponent(q)}&archived=${archived}`), [q, archived]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-2xl font-semibold">Projects</h1>
        <button className="btn-primary" onClick={() => setCreating((c) => !c)} aria-expanded={creating}>
          {creating ? "Close" : "New project"}
        </button>
      </div>
      {creating && <NewProjectForm onCreated={(p) => nav(`/projects/${p.id}`)} />}
      <div className="flex flex-wrap items-center gap-3">
        <div className="w-full max-w-sm">
          <label htmlFor="proj-search" className="sr-only">Search projects</label>
          <input id="proj-search" className="input" placeholder="Search projects" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived
        </label>
      </div>
      <Section title={archived ? "Archived projects" : "Your projects"}>
        <LoadState
          state={list}
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState title={q ? "No projects match your search" : "No projects yet"}>
              {!q && "Create a project, then add meeting notes or documents to extract requirements."}
            </EmptyState>
          }
        >
          {(d) => (
            <ul className="grid gap-4 md:grid-cols-2">
              {d.items.map((p) => (
                <li key={p.id} className="card">
                  <div className="flex items-start justify-between gap-2">
                    <Link to={`/projects/${p.id}`} className="text-base font-semibold text-brand-700 hover:underline">
                      {p.name}
                    </Link>
                    {p.is_demo && <StatusBadge status="draft" />}
                  </div>
                  <p className="mt-1 line-clamp-2 text-sm text-slate-700">{p.description || "No description"}</p>
                  <dl className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
                    <Stat label="Sources" value={p.source_count} />
                    <Stat label="Requirements" value={p.requirement_total} />
                    <Stat label="Open questions" value={p.open_questions} warn={p.open_questions > 0} />
                    <Stat label="Conflicts" value={p.open_conflicts} warn={p.open_conflicts > 0} />
                  </dl>
                  <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-700">
                    <span>Latest SRS: {p.latest_srs ? `v${p.latest_srs.version} (${p.latest_srs.status})` : "none yet"}</span>
                    {p.processing_sources > 0 && <StatusBadge status="processing" />}
                    {p.failed_sources > 0 && <span className="rounded bg-red-100 px-2 py-0.5 text-red-900">{p.failed_sources} failed source(s)</span>}
                    {p.last_activity && <span>Last activity: {p.last_activity.action} · {new Date(p.last_activity.at).toLocaleString()}</span>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </LoadState>
      </Section>
    </div>
  );
}

function Stat({ label, value, warn }: { label: string; value: number; warn?: boolean }) {
  return (
    <div>
      <dt className="text-xs text-slate-600">{label}</dt>
      <dd className={`text-lg font-semibold ${warn ? "text-amber-700" : ""}`}>{value}</dd>
    </div>
  );
}
