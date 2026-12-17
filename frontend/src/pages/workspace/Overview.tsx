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
    { done: p.source_count > 0, label: "Add a source (paste notes or upload a document)", to: "sources" },
    { done: p.requirement_total > 0, label: "Review candidate requirements", to: "requirements" },
    { done: p.open_questions === 0 && p.requirement_total > 0, label: "Answer clarification questions", to: "clarifications" },
    { done: reqCount("approved") > 0, label: "Approve requirements and resolve conflicts", to: "requirements" },
    { done: !!p.latest_srs, label: "Generate and review an SRS", to: "srs" },
  ];

  return (
    <div className="space-y-8">
      {p.description && <p className="max-w-3xl text-slate-800">{p.description}</p>}
      {p.goals && <p className="max-w-3xl text-sm text-slate-700"><strong>Goals:</strong> {p.goals}</p>}
      <dl className="grid grid-cols-2 gap-4 md:grid-cols-5">
        {[
          ["Sources", p.source_count],
          ["Requirements", p.requirement_total],
          ["Approved", reqCount("approved")],
          ["Unanswered questions", p.open_questions],
          ["Open conflicts", p.open_conflicts],
        ].map(([k, v]) => (
          <div key={k} className="card">
            <dt className="text-xs text-slate-600">{k}</dt>
            <dd className="text-2xl font-semibold">{v}</dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-slate-700">Latest SRS: {p.latest_srs ? `version ${p.latest_srs.version} (${p.latest_srs.status})` : "none generated yet"}</p>

      <Section title="Next steps">
        <ol className="space-y-2">
          {steps.map((s) => (
            <li key={s.label} className="flex items-center gap-2 text-sm">
              <span aria-hidden>{s.done ? "✅" : "⬜"}</span>
              <span className="sr-only">{s.done ? "Done:" : "To do:"}</span>
              <Link className="text-brand-700 underline" to={`/projects/${pid}/${s.to}`}>{s.label}</Link>
            </li>
          ))}
        </ol>
      </Section>

      <Section title="Processing status">
        {retry.error && <p role="alert" className="text-sm text-red-700">{retry.error}</p>}
        <LoadState state={jobs} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No background jobs yet" />}>
          {(d) => (
            <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
              {d.items.map((j) => (
                <li key={j.id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                  <span>
                    <strong>{j.kind.replace(/_/g, " ")}</strong> <StatusBadge status={j.status} />
                    {j.status === "running" && ` ${j.progress}%`}
                    {j.error && <span className="block text-red-800">{j.error}</span>}
                  </span>
                  {j.status === "failed" && canEdit && (
                    <button className="btn-secondary" disabled={retry.busy} onClick={() => void doRetry(j)}>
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
            <ul className="space-y-1 text-sm text-slate-800">
              {d.items.map((a, i) => (
                <li key={i}>
                  <code className="rounded bg-slate-100 px-1">{a.action}</code> · {new Date(a.at).toLocaleString()}
                </li>
              ))}
            </ul>
          )}
        </LoadState>
      </Section>
    </div>
  );
}
