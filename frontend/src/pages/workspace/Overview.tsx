import { Link } from "react-router-dom";

import { EmptyState, LoadState, Section, StatusBadge } from "../../components/ui";
import { api, type Job, waitForJob } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { WsProps } from "../Workspace";

export default function Overview({ pid, project: p, canEdit, refreshProject }: WsProps) {
  const jobs = useLoad(() => api.get<{ items: Job[] }>(`/api/projects/${pid}/jobs?limit=10`), [pid]);
  const activity = useLoad(() => api.get<{ items: { action: string; at: string }[] }>(`/api/projects/${pid}/activity?limit=8`), [pid]);
  const retry = useAction();
  const reqCount = (s: string) => p.requirements[s] ?? 0;

  const doRetry = async (j: Job) => {
    await retry.run(async () => {
      await api.post(`/api/projects/${pid}/jobs/${j.id}/retry`);
      await waitForJob(pid, j.id);
      await Promise.all([jobs.reload(), refreshProject()]);
    });
  };

  const steps = [
    {
      done: p.source_count > 0,
      label: "Add a source (paste notes or upload a document)",
      detail: p.source_count > 0 ? `${p.source_count} source(s) added` : "Paste a transcript or try a one-click sample",
      action: p.source_count > 0 ? "Manage sources" : "Add source",
      to: "sources",
    },
    {
      done: p.requirement_total > 0,
      label: "Review candidate requirements",
      detail: p.requirement_total > 0 ? `${p.requirement_total} candidate(s) extracted with evidence` : "Process a source to extract requirements",
      action: "Review",
      to: "requirements",
    },
    {
      done: p.open_questions === 0 && p.requirement_total > 0,
      label: "Answer clarification questions",
      detail: p.open_questions > 0 ? `${p.open_questions} open question(s) waiting for your input` : "No open questions remaining",
      action: p.open_questions > 0 ? "Answer now" : "View",
      to: "clarifications",
    },
    {
      done: reqCount("approved") > 0 && p.open_conflicts === 0,
      label: "Approve requirements and resolve conflicts",
      detail: p.open_conflicts > 0
        ? `${p.open_conflicts} conflict(s) need resolution before approval`
        : `${reqCount("approved")} requirement(s) approved`,
      action: p.open_conflicts > 0 ? "Resolve conflicts" : "Approve",
      to: "requirements",
    },
    {
      done: !!p.latest_srs,
      label: "Generate, edit, and export SRS",
      detail: p.latest_srs ? `Latest: v${p.latest_srs.version} (${p.latest_srs.status})` : "Generate a 16-section SRS draft with DOCX & PDF export",
      action: p.latest_srs ? "Open SRS" : "Generate draft",
      to: "srs",
    },
  ];

  const completedSteps = steps.filter((s) => s.done).length;
  const pct = Math.round((completedSteps / steps.length) * 100);

  const statCards: { label: string; value: number; to: string; accent: string }[] = [
    { label: "Sources", value: p.source_count, to: "sources", accent: "text-slate-900" },
    { label: "Requirements", value: p.requirement_total, to: "requirements", accent: "text-brand-700" },
    { label: "Approved", value: reqCount("approved"), to: "requirements", accent: "text-emerald-700" },
    { label: "Unanswered questions", value: p.open_questions, to: "clarifications", accent: p.open_questions > 0 ? "text-amber-600" : "text-slate-900" },
    { label: "Open conflicts", value: p.open_conflicts, to: "requirements", accent: p.open_conflicts > 0 ? "text-red-700" : "text-slate-900" },
  ];

  return (
    <div className="space-y-8">
      {p.description && <p className="max-w-3xl text-sm leading-relaxed text-slate-700">{p.description}</p>}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {statCards.map((c) => (
          <Link key={c.label} to={`/projects/${pid}/${c.to}`} className="card-interactive block">
            <p className="text-xs font-medium text-slate-500">{c.label}</p>
            <p className={`mt-1 text-2xl font-bold ${c.accent}`}>{c.value}</p>
            <p className="mt-1 text-[11px] font-medium text-brand-700">Open →</p>
          </Link>
        ))}
      </div>

      <Section
        title="Interactive workflow"
        actions={<span className="text-xs font-semibold text-brand-700">{completedSteps} of {steps.length} complete ({pct}%)</span>}
      >
        <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
          <div className="h-full rounded-full bg-brand-600 transition-all duration-300" style={{ width: `${pct}%` }} />
        </div>
        <ol className="space-y-2.5">
          {steps.map((s, idx) => (
            <li key={s.label}>
              <Link
                to={`/projects/${pid}/${s.to}`}
                className={`card-interactive flex flex-wrap items-center justify-between gap-3 py-3.5 ${
                  s.done ? "border-emerald-200/80 bg-emerald-50/30" : ""
                }`}
              >
                <div className="flex items-start gap-3">
                  <span
                    aria-hidden
                    className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                      s.done ? "bg-emerald-600 text-white" : "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100"
                    }`}
                  >
                    {s.done ? "✓" : idx + 1}
                  </span>
                  <div>
                    <span className="sr-only">{s.done ? "Done:" : "To do:"}</span>
                    <p className="text-sm font-semibold text-slate-900">{s.label}</p>
                    <p className="text-xs text-slate-600">{s.detail}</p>
                  </div>
                </div>
                <span className="rounded-md bg-brand-50 px-2.5 py-1 text-xs font-semibold text-brand-700">
                  {s.action} →
                </span>
              </Link>
            </li>
          ))}
        </ol>
      </Section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Processing status">
          {retry.error && <p role="alert" className="text-sm text-red-700">{retry.error}</p>}
          <LoadState state={jobs} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No background jobs yet" />}>
            {(d) => (
              <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white shadow-sm">
                {d.items.map((j) => (
                  <li key={j.id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                    <span>
                      <strong className="capitalize">{j.kind.replace(/_/g, " ")}</strong> <StatusBadge status={j.status} />
                      {j.status === "running" && ` ${j.progress}%`}
                      {j.error && <span className="block text-red-800">{j.error}</span>}
                    </span>
                    {j.status === "failed" && canEdit && (
                      <button className="btn-secondary py-1 text-xs" disabled={retry.busy} onClick={() => void doRetry(j)}>
                        Retry
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </LoadState>
        </Section>

        <Section title="Recent activity">
          <LoadState state={activity} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No activity yet" />}>
            {(d) => (
              <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white p-2 text-sm text-slate-800 shadow-sm">
                {d.items.map((a, i) => (
                  <li key={i} className="flex items-center justify-between gap-2 px-2 py-2">
                    <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-800">{a.action}</code>
                    <span className="text-xs text-slate-500">{new Date(a.at).toLocaleString()}</span>
                  </li>
                ))}
              </ul>
            )}
          </LoadState>
        </Section>
      </div>
    </div>
  );
}
