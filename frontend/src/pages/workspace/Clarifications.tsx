import { useState } from "react";

import { Badge, EmptyState, ErrorBanner, LoadState, Section, StatusBadge, TextArea } from "../../components/ui";
import { api } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { Question } from "../../lib/types";
import type { WsProps } from "../Workspace";

export function QuestionCard({ q, pid, canEdit, onChanged }: { q: Question; pid: string; canEdit: boolean; onChanged: () => Promise<void> }) {
  const [answer, setAnswer] = useState("");
  const [touched, setTouched] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const act = useAction();
  const base = `/api/projects/${pid}/clarifications/${q.id}`;

  const submit = async () => {
    setTouched(true);
    if (!answer.trim()) return;
    const r = await act.run(() => api.post<{ warning: string | null; decision: string | null; conflicts: string[] }>(`${base}/answer`, { answer: answer.trim() }));
    if (r) {
      setNote(
        r.warning ?? (r.conflicts.length ? `Recorded ${r.decision} but it conflicts with approved memory — review it under Requirements.` : r.decision ? `Recorded decision ${r.decision}.` : null),
      );
      setAnswer("");
      setTouched(false);
      await onChanged();
    }
  };
  const simple = async (path: string) => {
    if (await act.run(() => api.post(`${base}/${path}`))) await onChanged();
  };

  return (
    <li className="card space-y-2" data-testid="question">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="font-medium">{q.question}</p>
        <div className="flex gap-1">
          {q.critical && <Badge tone="red">critical</Badge>}
          <StatusBadge status={q.status} />
        </div>
      </div>
      <p className="text-sm text-slate-700"><strong>Why it matters:</strong> {q.why_it_matters}</p>
      {q.requirement_display_id && <p className="text-xs text-slate-600">Affects requirement {q.requirement_display_id}</p>}
      {q.answer && <p className="rounded bg-green-50 p-2 text-sm"><strong>Answer:</strong> {q.answer}</p>}
      {note && <p role="status" className="text-sm text-slate-800">{note}</p>}
      {act.error && <ErrorBanner message={act.error} />}
      {canEdit && q.status !== "answered" && (
        <div className="space-y-2">
          <TextArea label="Your answer" value={answer} onChange={setAnswer} rows={2} />
          {touched && !answer.trim() && <p role="alert" className="text-sm text-red-700">Enter an answer, or defer the question.</p>}
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" disabled={act.busy} onClick={() => void submit()}>Save answer</button>
            {q.status === "open" ? (
              <button className="btn-secondary" disabled={act.busy} onClick={() => void simple("defer")}>Defer</button>
            ) : (
              <button className="btn-secondary" disabled={act.busy} onClick={() => void simple("reopen")}>Reopen</button>
            )}
          </div>
        </div>
      )}
    </li>
  );
}

export default function Clarifications({ pid, canEdit, refreshProject }: WsProps) {
  const [filter, setFilter] = useState("");
  const list = useLoad(() => api.get<{ items: Question[]; unresolved: number }>(`/api/projects/${pid}/clarifications?status=${filter}`), [pid, filter]);
  const gen = useAction();
  const changed = async () => {
    await Promise.all([list.reload(), refreshProject()]);
  };
  return (
    <Section
      title="Clarification questions"
      actions={
        canEdit && (
          <button className="btn-secondary" disabled={gen.busy} onClick={() => void gen.run(async () => { await api.post(`/api/projects/${pid}/clarifications/generate`); await changed(); })}>
            Check for new questions
          </button>
        )
      }
    >
      {gen.error && <ErrorBanner message={gen.error} />}
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-sm" role="status">
          <strong>{list.data?.unresolved ?? "…"}</strong> unresolved (open or deferred)
        </p>
        <select aria-label="Filter questions" className="input max-w-[12rem]" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">All questions</option>
          <option value="open">Open</option>
          <option value="deferred">Deferred</option>
          <option value="answered">Answered</option>
        </select>
      </div>
      <LoadState state={list} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No questions">Nothing needs clarification right now. Add sources to generate questions.</EmptyState>}>
        {(d) => <ul className="space-y-3">{d.items.map((q) => <QuestionCard key={q.id} q={q} pid={pid} canEdit={canEdit} onChanged={changed} />)}</ul>}
      </LoadState>
    </Section>
  );
}
