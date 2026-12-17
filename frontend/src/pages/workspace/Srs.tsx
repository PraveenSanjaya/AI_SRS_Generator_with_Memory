import { useEffect, useMemo, useState } from "react";

import { Badge, EmptyState, ErrorBanner, Field, LoadState, Section, StatusBadge, TextInput } from "../../components/ui";
import { api, download, waitForJob } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { SrsVersion, SrsVersionSummary } from "../../lib/types";
import type { WsProps } from "../Workspace";

interface Doc { id: string; title: string; versions: SrsVersionSummary[] }
interface Cmp { sections: { key: string; title: string; state: string; diff: string }[] }

export function VersionSelect({ versions, value, onChange, label }: { versions: SrsVersionSummary[]; value: string; onChange: (id: string) => void; label: string }) {
  return (
    <Field label={label}>
      {(id) => (
        <select id={id} className="input" value={value} onChange={(e) => onChange(e.target.value)}>
          {versions.map((v) => <option key={v.id} value={v.id}>v{v.version} — {v.status}{v.change_note ? ` — ${v.change_note}` : ""}</option>)}
        </select>
      )}
    </Field>
  );
}

export default function Srs({ pid, role, canEdit }: WsProps) {
  const docs = useLoad(() => api.get<{ items: Doc[] }>(`/api/projects/${pid}/srs`), [pid]);
  const [versionId, setVersionId] = useState("");
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [override, setOverride] = useState("");
  const [cmpTo, setCmpTo] = useState("");
  const [cmp, setCmp] = useState<Cmp | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const gen = useAction();
  const save = useAction();
  const appr = useAction();
  const exp = useAction();
  const cmpAct = useAction();

  const doc = docs.data?.items[0];
  const versions = useMemo(() => doc?.versions ?? [], [doc?.versions]);
  useEffect(() => {
    if (versions.length && !versions.some((v) => v.id === versionId)) setVersionId(versions[0].id);
  }, [versions, versionId]);
  const ver = useLoad(() => (versionId ? api.get<SrsVersion>(`/api/projects/${pid}/srs/versions/${versionId}`) : Promise.resolve(null)), [versionId, pid]);
  useEffect(() => { setEdits({}); setCmp(null); }, [versionId]);

  const generate = async () => {
    setStatus("Generating SRS draft…");
    const ok = await gen.run(async () => {
      const job = await api.post<{ id: string }>(`/api/projects/${pid}/srs/generate`, { document_id: doc?.id ?? null });
      const done = await waitForJob(pid, job.id);
      if (done.status === "failed") throw new Error(done.error);
      const newId = done.result.version_id as string;
      await docs.reload();
      setVersionId(newId);
    });
    setStatus(ok === undefined && gen.error ? null : "Draft generated.");
  };

  const dirty = Object.keys(edits).length > 0;
  const saveVersion = async () => {
    if (!doc || !ver.data) return;
    const r = await save.run(() => api.post<SrsVersion>(`/api/projects/${pid}/srs/${doc.id}/versions`, { base_version: ver.data!.version, sections: edits, change_note: note }));
    if (r) {
      setNote("");
      await docs.reload();
      setVersionId(r.id);
    }
  };
  const approve = async () => {
    const r = await appr.run(() => api.post(`/api/projects/${pid}/srs/versions/${versionId}/approve`, { override_reason: override }));
    if (r) { setOverride(""); await Promise.all([docs.reload(), ver.reload()]); }
  };
  const exportAs = async (fmt: "docx" | "pdf") => {
    await exp.run(() => download(`/api/projects/${pid}/srs/versions/${versionId}/export?format=${fmt}`, `SRS_v${ver.data?.version}.${fmt}`));
  };
  const compare = async (targetId?: string) => {
    const cmpId = targetId ?? cmpTo;
    if (!doc || !ver.data || !cmpId) return;
    const other = versions.find((v) => v.id === cmpId);
    if (!other) return;
    const r = await cmpAct.run(() => api.get<Cmp>(`/api/projects/${pid}/srs/${doc.id}/compare?from=${Math.min(other.version, ver.data!.version)}&to=${Math.max(other.version, ver.data!.version)}`));
    if (r) setCmp(r);
  };

  return (
    <div className="space-y-6">
      <Section title="SRS versions" actions={canEdit && <button className="btn-primary" disabled={gen.busy} onClick={() => void generate()}>{doc ? "Regenerate as new version" : "Generate SRS draft"}</button>}>
        {gen.error && <ErrorBanner message={gen.error} />}
        {status && <p role="status" className="text-sm">{status}</p>}
        <LoadState state={docs} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No SRS yet">Generate a draft from your approved requirements. Unresolved questions are labelled in the draft.</EmptyState>}>
          {() => (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <VersionSelect versions={versions} value={versionId} onChange={setVersionId} label="Version" />
                {versions.length > 1 && (
                  <div className="flex items-end gap-2">
                    <VersionSelect versions={versions.filter((v) => v.id !== versionId)} value={cmpTo || versions.find((v) => v.id !== versionId)?.id || ""} onChange={setCmpTo} label="Compare with" />
                    <button className="btn-secondary" disabled={cmpAct.busy} onClick={() => { const target = cmpTo || versions.find((v) => v.id !== versionId)?.id || ""; if (!cmpTo && target) setCmpTo(target); void compare(target); }}>Compare</button>
                  </div>
                )}
              </div>
              {cmpAct.error && <ErrorBanner message={cmpAct.error} />}
              {cmp && (
                <section className="card space-y-2" aria-label="Version comparison">
                  <h3 className="font-semibold">Differences</h3>
                  {cmp.sections.filter((s) => s.state !== "same").length === 0 ? <p className="text-sm">No differences.</p> : cmp.sections.filter((s) => s.state !== "same").map((s) => (
                    <details key={s.key} open><summary className="cursor-pointer text-sm font-medium">{s.title} <Badge tone="amber">{s.state}</Badge></summary><pre className="overflow-x-auto whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs">{s.diff}</pre></details>
                  ))}
                </section>
              )}
              <LoadState state={ver}>
                {(v) => v && (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <StatusBadge status={v.status} />
                      {v.generation?.mock_ai && <Badge tone="amber">generated with MOCK AI</Badge>}
                      {v.override_reason && <Badge tone="red">approved with override: {v.override_reason}</Badge>}
                    </div>
                    {v.blockers.length > 0 && (
                      <div role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                        <strong>Approval blockers:</strong> {v.blockers.join("; ")}.
                        {role === "owner" ? " An owner may approve anyway by recording a reason." : " Ask a project owner to approve with an override."}
                      </div>
                    )}
                    <div className="flex flex-wrap gap-2">
                      <button className="btn-secondary" disabled={exp.busy} onClick={() => void exportAs("docx")}>Export DOCX</button>
                      <button className="btn-secondary" disabled={exp.busy} onClick={() => void exportAs("pdf")}>Export PDF</button>
                    </div>
                    {exp.error && <ErrorBanner message={exp.error} />}
                    {v.sections.map((s) => (
                      <div key={s.key} className="card space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <label htmlFor={`sec-${s.key}`} className="font-semibold">{s.title}</label>
                          {s.manual && <Badge tone="purple">manually edited</Badge>}
                        </div>
                        <textarea id={`sec-${s.key}`} className="input font-mono text-xs" rows={Math.min(14, Math.max(4, s.content.split("\n").length + 1))} readOnly={!canEdit} value={edits[s.key] ?? s.content}
                          onChange={(e) => setEdits({ ...edits, [s.key]: e.target.value })} />
                        {s.regenerated && (
                          <div className="rounded border border-purple-300 bg-purple-50 p-2 text-xs">
                            <p className="font-medium text-purple-900">Regeneration produced different text, but your manual edit was kept.</p>
                            {canEdit && <button className="btn-secondary mt-1" onClick={() => setEdits({ ...edits, [s.key]: s.regenerated! })}>Load regenerated text into editor</button>}
                          </div>
                        )}
                      </div>
                    ))}
                    {canEdit && (
                      <div className="card space-y-3">
                        <TextInput label="Change note" value={note} onChange={setNote} />
                        {save.error && <ErrorBanner message={save.error} />}
                        <button className="btn-primary" disabled={!dirty || save.busy} onClick={() => void saveVersion()}>Save as new version (v{v.version + 1})</button>
                        <p className="text-xs text-slate-600">Saved versions are immutable. Editing creates a new version.</p>
                      </div>
                    )}
                    {canEdit && v.status !== "approved" && (
                      <div className="card space-y-3">
                        <h3 className="font-semibold">Approve this version</h3>
                        {v.blockers.length > 0 && role === "owner" && <TextInput label="Override reason (recorded in the audit log)" value={override} onChange={setOverride} />}
                        {appr.error && <ErrorBanner message={appr.error} />}
                        <button className="btn-primary" disabled={appr.busy || (v.blockers.length > 0 && !override.trim())} onClick={() => void approve()}>Approve version {v.version}</button>
                      </div>
                    )}
                  </div>
                )}
              </LoadState>
            </div>
          )}
        </LoadState>
      </Section>
    </div>
  );
}
