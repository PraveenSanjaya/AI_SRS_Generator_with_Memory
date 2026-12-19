import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { Badge, EmptyState, ErrorBanner, LoadState, Section, StatusBadge, TextArea, TextInput } from "../components/ui";
import { api } from "../lib/api";
import { useAction, useLoad } from "../lib/hooks";
import type { Project } from "../lib/types";

interface ExampleProject {
  slug: string;
  name: string;
  short_title: string;
  category: string;
  description: string;
  goals: string;
  highlights: string[];
}

const STARTER_TEMPLATES = [
  {
    label: "E-Commerce Checkout",
    name: "QuickCart Checkout Platform",
    description: "Online shopping cart, coupon validation, payment confirmation, and order tracking.",
    goals: "Let customers complete checkout quickly with clear inventory checks, order receipts, and refund rules.",
  },
  {
    label: "Telehealth Portal",
    name: "CareLink Video Consultations",
    description: "Patient appointment booking, video visit rooms, and clinician notes.",
    goals: "Enable patients to book remote visits safely while ensuring clinician scheduling and privacy controls.",
  },
  {
    label: "Smart Parking App",
    name: "ParkEase Campus Parking",
    description: "Live parking spot availability, permit passes, and gate entry alerts.",
    goals: "Help commuters find open parking bays in real time and let campus admins manage permits.",
  },
];

function projectProgress(p: Project): { done: number; total: number; nextLabel: string; nextTab: string } {
  const approved = p.requirements.approved ?? 0;
  const steps = [
    p.source_count > 0,
    p.requirement_total > 0,
    p.open_questions === 0 && p.requirement_total > 0,
    approved > 0 && p.open_conflicts === 0,
    !!p.latest_srs,
  ];
  const done = steps.filter(Boolean).length;
  if (p.source_count === 0) return { done, total: 5, nextLabel: "Add notes or docs", nextTab: "sources" };
  if (p.open_conflicts > 0) return { done, total: 5, nextLabel: `Resolve ${p.open_conflicts} conflict(s)`, nextTab: "requirements" };
  if (p.open_questions > 0) return { done, total: 5, nextLabel: `Answer ${p.open_questions} question(s)`, nextTab: "clarifications" };
  if (approved === 0) return { done, total: 5, nextLabel: "Approve requirements", nextTab: "requirements" };
  if (!p.latest_srs) return { done, total: 5, nextLabel: "Generate SRS", nextTab: "srs" };
  return { done, total: 5, nextLabel: "Open SRS & export", nextTab: "srs" };
}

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
    <form onSubmit={submit} noValidate className="card space-y-4 border-brand-200 bg-white" aria-label="Create project">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-slate-900">Create a new project</p>
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-slate-500">Quick fill:</span>
          {STARTER_TEMPLATES.map((tpl) => (
            <button
              key={tpl.label}
              type="button"
              className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700"
              onClick={() => {
                setName(tpl.name);
                setDescription(tpl.description);
                setGoals(tpl.goals);
                setTouched(false);
              }}
            >
              {tpl.label}
            </button>
          ))}
        </div>
      </div>
      <TextInput label="Project name" value={name} onChange={setName} required placeholder="e.g. Table Talk Reservations" />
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
  const [launchingSlug, setLaunchingSlug] = useState<string | null>(null);
  const list = useLoad(() => api.get<{ items: Project[]; total: number }>(`/api/projects?q=${encodeURIComponent(q)}&archived=${archived}`), [q, archived]);
  const examples = useLoad(() => api.get<{ items: ExampleProject[] }>("/api/projects/examples"), []);
  const launch = useAction();

  const launchExample = async (slug: string) => {
    setLaunchingSlug(slug);
    const p = await launch.run(() => api.post<Project>(`/api/projects/examples/${slug}`));
    setLaunchingSlug(null);
    if (p) nav(`/projects/${p.id}`);
  };

  const items = list.data?.items ?? [];
  const totalApproved = items.reduce((acc, p) => acc + (p.requirements.approved ?? 0), 0);
  const totalQuestions = items.reduce((acc, p) => acc + p.open_questions, 0);
  const totalConflicts = items.reduce((acc, p) => acc + p.open_conflicts, 0);

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Projects</h1>
          <p className="mt-1 text-sm text-slate-600">
            Open a workspace to paste notes, review extracted requirements, resolve conflicts, and export versioned SRS documents.
          </p>
        </div>
        <button className="btn-primary" onClick={() => setCreating((c) => !c)} aria-expanded={creating}>
          {creating ? "Close form" : "New project"}
        </button>
      </div>

      {creating && <NewProjectForm onCreated={(p) => nav(`/projects/${p.id}`)} />}

      {items.length > 0 && (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="card py-3.5">
            <dt className="text-xs font-medium text-slate-500">Active projects</dt>
            <dd className="mt-1 text-2xl font-bold text-slate-900">{items.length}</dd>
          </div>
          <div className="card py-3.5">
            <dt className="text-xs font-medium text-slate-500">Approved requirements</dt>
            <dd className="mt-1 text-2xl font-bold text-emerald-700">{totalApproved}</dd>
          </div>
          <div className="card py-3.5">
            <dt className="text-xs font-medium text-slate-500">Open questions</dt>
            <dd className={`mt-1 text-2xl font-bold ${totalQuestions > 0 ? "text-amber-600" : "text-slate-900"}`}>{totalQuestions}</dd>
          </div>
          <div className="card py-3.5">
            <dt className="text-xs font-medium text-slate-500">Open conflicts</dt>
            <dd className={`mt-1 text-2xl font-bold ${totalConflicts > 0 ? "text-red-700" : "text-slate-900"}`}>{totalConflicts}</dd>
          </div>
        </dl>
      )}

      <Section
        title={archived ? "Archived projects" : "Your projects"}
        actions={
          <div className="flex flex-wrap items-center gap-3">
            <div className="w-56">
              <label htmlFor="proj-search" className="sr-only">Search projects</label>
              <input id="proj-search" className="input py-1.5" placeholder="Search projects…" value={q} onChange={(e) => setQ(e.target.value)} />
            </div>
            <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived
            </label>
          </div>
        }
      >
        <LoadState
          state={list}
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState title={q ? "No projects match your search" : "No projects yet"}>
              {!q && "Create your own project above or launch one of the working interactive examples below."}
            </EmptyState>
          }
        >
          {(d) => (
            <ul className="grid gap-4 md:grid-cols-2">
              {d.items.map((p) => {
                const prog = projectProgress(p);
                const pct = Math.round((prog.done / prog.total) * 100);
                return (
                  <li key={p.id} className="card-interactive flex flex-col justify-between gap-4">
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <Link to={`/projects/${p.id}`} className="text-base font-semibold text-brand-700 hover:text-brand-900 hover:underline">
                          {p.name}
                        </Link>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {p.is_demo && <Badge tone="blue">demo</Badge>}
                          {p.latest_srs && <Badge tone="green">SRS v{p.latest_srs.version}</Badge>}
                        </div>
                      </div>
                      <p className="mt-1 line-clamp-2 text-sm text-slate-600">{p.description || "No description yet — open the workspace to add notes."}</p>

                      <dl className="mt-4 grid grid-cols-4 gap-2 rounded-lg bg-slate-50 p-2.5 text-center">
                        <Stat label="Sources" value={p.source_count} />
                        <Stat label="Reqs" value={p.requirement_total} />
                        <Stat label="Questions" value={p.open_questions} warn={p.open_questions > 0} />
                        <Stat label="Conflicts" value={p.open_conflicts} danger={p.open_conflicts > 0} />
                      </dl>

                      <div className="mt-3">
                        <div className="flex items-center justify-between text-xs text-slate-600">
                          <span>Workflow progress</span>
                          <span className="font-medium text-slate-800">{prog.done}/{prog.total} steps</span>
                        </div>
                        <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                          <div className="h-full rounded-full bg-brand-600 transition-all duration-300" style={{ width: `${pct}%` }} />
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-600">
                      <div className="flex flex-wrap items-center gap-2">
                        {p.processing_sources > 0 && <StatusBadge status="processing" />}
                        {p.failed_sources > 0 && <Badge tone="red">{p.failed_sources} failed</Badge>}
                        {p.last_activity && (
                          <span>Updated {new Date(p.last_activity.at).toLocaleDateString()}</span>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <Link
                          to={`/projects/${p.id}/${prog.nextTab}`}
                          className="rounded-md bg-brand-50 px-2.5 py-1.5 font-medium text-brand-700 transition hover:bg-brand-100"
                        >
                          {prog.nextLabel}
                        </Link>
                        <Link to={`/projects/${p.id}`} className="btn-secondary py-1 text-xs">
                          Open →
                        </Link>
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </LoadState>
      </Section>

      {!archived && examples.data && examples.data.items.length > 0 && (
        <Section title="Try a working interactive example">
          <p className="text-sm text-slate-600">
            Launch any of these pre-built fictional examples with one click. Each loads real meeting notes, extracted requirements with source evidence, recorded decisions, open conflicts or prompt-injection flags, and a downloadable SRS draft.
          </p>
          {launch.error && <ErrorBanner message={launch.error} />}
          <div className="grid gap-4 md:grid-cols-3">
            {examples.data.items.map((ex) => {
              const alreadyAdded = items.some((p) => p.name === ex.name);
              const busyThis = launchingSlug === ex.slug;
              return (
                <div key={ex.slug} className="card-interactive flex flex-col justify-between gap-4 border-slate-200 bg-gradient-to-b from-white to-slate-50/70 dark:from-slate-900 dark:to-slate-900">
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <Badge tone="blue">{ex.category}</Badge>
                      {alreadyAdded && <Badge tone="green">Ready in your projects</Badge>}
                    </div>
                    <h3 className="text-base font-semibold text-slate-900">{ex.short_title}</h3>
                    <p className="text-xs leading-relaxed text-slate-600">{ex.description}</p>
                    <ul className="space-y-1 pt-1">
                      {ex.highlights.map((h) => (
                        <li key={h} className="flex items-center gap-1.5 text-xs text-slate-700">
                          <span aria-hidden className="text-brand-600">✓</span>
                          <span>{h}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                  <button
                    type="button"
                    className={alreadyAdded ? "btn-secondary w-full" : "btn-primary w-full"}
                    disabled={launch.busy}
                    onClick={() => void launchExample(ex.slug)}
                  >
                    {busyThis ? "Preparing interactive demo…" : alreadyAdded ? "Open example workspace →" : "Launch interactive example →"}
                  </button>
                </div>
              );
            })}
          </div>
        </Section>
      )}
    </div>
  );
}

function Stat({ label, value, warn, danger }: { label: string; value: number; warn?: boolean; danger?: boolean }) {
  const color = danger ? "text-red-700" : warn ? "text-amber-700" : "text-slate-900";
  return (
    <div>
      <dt className="text-[11px] text-slate-500">{label}</dt>
      <dd className={`text-base font-bold ${color}`}>{value}</dd>
    </div>
  );
}
