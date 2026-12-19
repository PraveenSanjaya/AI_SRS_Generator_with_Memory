import { useState } from "react";

import { Badge, EmptyState, ErrorBanner, LoadState, Section, StatusBadge, TextInput } from "../../components/ui";
import { api } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { IssueDraft, IssueResult, Requirement } from "../../lib/types";
import type { WsProps } from "../Workspace";

interface Cfg { provider: string; repository: string | null; validated: boolean; mock: boolean }

export function IssuePreview({ drafts, repo, selectedCount, confirmed, onConfirm, onCreate, busy, results }: {
  drafts: IssueDraft[]; repo: string; selectedCount: number; confirmed: boolean; onConfirm: (v: boolean) => void; onCreate: () => void; busy: boolean;
  results: { overall: string; results: IssueResult[] } | null;
}) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-700">Preview only — nothing has been created yet.</p>
      <ul className="space-y-3">
        {drafts.map((d) => (
          <li key={d.requirement_id} className="card space-y-1" data-testid="issue-draft">
            <p className="font-medium">{d.title}</p>
            <div className="flex gap-1">{d.labels.map((l) => <Badge key={l}>{l}</Badge>)}{d.already_created && <Badge tone="green">already created #{d.already_created.number}</Badge>}</div>
            <pre className="whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs">{d.body}</pre>
          </li>
        ))}
      </ul>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={confirmed} onChange={(e) => onConfirm(e.target.checked)} />
        <span>I confirm that this will create up to {selectedCount} issue(s) in <strong>{repo}</strong>.</span>
      </label>
      <button className="btn-primary" disabled={!confirmed || busy} onClick={onCreate}>Create issues</button>
      {results && (
        <div role="status" className="card space-y-2">
          <p className="font-medium">Result: <StatusBadge status={results.overall} /></p>
          <ul className="space-y-1 text-sm">
            {results.results.map((r) => (
              <li key={r.requirement_id}>
                <strong>{r.ref}</strong> <StatusBadge status={r.status} /> {r.url && <a className="text-brand-700 underline" href={r.url} target="_blank" rel="noreferrer">#{r.number}</a>} {r.error && <span className="text-red-800">{r.error}</span>}
              </li>
            ))}
          </ul>
          {results.results.some((r) => r.status === "retry") && <p className="text-xs">Items marked “retry” were not created. Click “Create issues” again to retry only those; existing issues are never duplicated.</p>}
        </div>
      )}
    </div>
  );
}

export default function Integrations({ pid, canEdit }: WsProps) {
  const cfg = useLoad(() => api.get<Cfg>(`/api/projects/${pid}/integrations/github`), [pid]);
  const repos = useLoad(() => api.get<{ items: string[] }>(`/api/projects/${pid}/integrations/github/repos`), [pid]);
  const reqs = useLoad(() => api.get<{ items: Requirement[] }>(`/api/projects/${pid}/requirements?status=approved&limit=200`), [pid]);
  const [repo, setRepo] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [drafts, setDrafts] = useState<IssueDraft[] | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [results, setResults] = useState<{ overall: string; results: IssueResult[] } | null>(null);
  const connect = useAction();
  const prev = useAction();
  const create = useAction();
  const repository = cfg.data?.repository ?? repo;
  const ids = [...selected];

  const toggle = (id: string) => {
    const s = new Set(selected);
    if (s.has(id)) s.delete(id); else s.add(id);
    setSelected(s);
    setDrafts(null);
    setConfirmed(false);
  };

  return (
    <div className="space-y-6">
      <Section title="GitHub repository">
        <LoadState state={cfg}>
          {(c) => (
            <div className="space-y-3">
              {c.mock && <p className="rounded bg-amber-50 p-2 text-xs text-amber-900">Mock integration: issues are kept in memory and nothing is sent to GitHub. Set GITHUB_MODE=live and GITHUB_TOKEN on the server for real issues.</p>}
              {c.validated && <p className="text-sm">Connected repository: <strong>{c.repository}</strong></p>}
              {canEdit && (
                <form className="flex flex-wrap items-end gap-2" onSubmit={async (e) => { e.preventDefault(); if (await connect.run(() => api.put(`/api/projects/${pid}/integrations/github`, { repository: repo.trim() }))) { await cfg.reload(); } }}>
                  <div className="min-w-[16rem] flex-1"><TextInput label="Repository (owner/name)" value={repo} onChange={setRepo} placeholder="acme/reservations" /></div>
                  <button className="btn-secondary" disabled={connect.busy || !repo.trim()} type="submit">Validate and save</button>
                </form>
              )}
              {canEdit && repos.data && repos.data.items.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-slate-500">Quick select:</span>
                  {repos.data.items.map((rname) => (
                    <button key={rname} type="button" onClick={() => setRepo(rname)} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700 hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700">
                      {rname}
                    </button>
                  ))}
                </div>
              )}
              {connect.error && <ErrorBanner message={connect.error} />}
            </div>
          )}
        </LoadState>
      </Section>

      <Section title="Select approved requirements">
        <LoadState state={reqs} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No approved requirements">Approve requirements first; only approved requirements can become issues.</EmptyState>}>
          {(d) => (
            <fieldset className="space-y-1">
              <legend className="sr-only">Approved requirements</legend>
              {d.items.map((r) => (
                <label key={r.id} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={selected.has(r.id)} onChange={() => toggle(r.id)} />
                  <span className="font-mono">{r.display_id}</span> {r.title}
                </label>
              ))}
            </fieldset>
          )}
        </LoadState>
        {canEdit && (
          <button className="btn-secondary" disabled={ids.length === 0 || !cfg.data?.validated || prev.busy} onClick={async () => {
            const r = await prev.run(() => api.post<{ items: IssueDraft[] }>(`/api/projects/${pid}/integrations/github/preview`, { requirement_ids: ids, repository: repository }));
            if (r) { setDrafts(r.items); setResults(null); setConfirmed(false); }
          }}>Preview issues</button>
        )}
        {!cfg.data?.validated && <p className="text-xs text-slate-600">Validate a repository above to enable previews.</p>}
        {prev.error && <ErrorBanner message={prev.error} />}
      </Section>

      {drafts && canEdit && (
        <Section title="Issue preview">
          {create.error && <ErrorBanner message={create.error} />}
          <IssuePreview drafts={drafts} repo={repository ?? ""} selectedCount={ids.length} confirmed={confirmed} onConfirm={setConfirmed} busy={create.busy} results={results}
            onCreate={async () => {
              const r = await create.run(() => api.post<{ overall: string; results: IssueResult[] }>(`/api/projects/${pid}/integrations/github/issues`, { requirement_ids: ids, repository, confirm: true }));
              if (r) setResults(r);
            }} />
        </Section>
      )}
    </div>
  );
}
