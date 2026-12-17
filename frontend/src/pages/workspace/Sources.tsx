import { useEffect, useState, type FormEvent } from "react";

import { EmptyState, ErrorBanner, LoadState, Section, StatusBadge, TextArea, TextInput } from "../../components/ui";
import { api, waitForJob } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { Source } from "../../lib/types";
import type { WsProps } from "../Workspace";

interface Preview extends Source {
  extracted_text: string;
  chunks: { id: string; location: string; text: string }[];
}

export default function Sources({ pid, canEdit, refreshProject, project }: WsProps) {
  const list = useLoad(() => api.get<{ items: Source[] }>(`/api/projects/${pid}/sources`), [pid]);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [touched, setTouched] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const add = useAction();
  const retry = useAction();
  const preview = useLoad(() => (selected ? api.get<Preview>(`/api/projects/${pid}/sources/${selected}`) : Promise.resolve(null)), [selected, pid]);

  const busyIds = list.data?.items.some((s) => s.status === "pending" || s.status === "processing");
  useEffect(() => {
    if (!busyIds) return;
    const t = setInterval(() => void list.reload(), 1500);
    return () => clearInterval(t);
  }, [busyIds, list]);

  const finish = async (resp: { job: { id: string } }) => {
    setStatus("Processing… extracting text, requirements and questions.");
    const job = await waitForJob(pid, resp.job.id);
    setStatus(job.status === "succeeded" ? "Processing finished." : `Processing failed: ${job.error}`);
    await Promise.all([list.reload(), refreshProject(), preview.reload()]);
  };

  const submitPaste = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (!title.trim() || !text.trim()) return;
    const r = await add.run(() => api.post<{ job: { id: string } }>(`/api/projects/${pid}/sources/paste`, { title: title.trim(), text }));
    if (r) {
      setTitle("");
      setText("");
      setTouched(false);
      await finish(r);
    }
  };
  const submitFile = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", file.name);
    const r = await add.run(() => api.upload<{ job: { id: string } }>(`/api/projects/${pid}/sources`, fd));
    if (r) {
      setFile(null);
      await finish(r);
    }
  };
  const doRetry = async (s: Source) => {
    const r = await retry.run(() => api.post<{ job: { id: string } }>(`/api/projects/${pid}/sources/${s.id}/process`));
    if (r) await finish(r);
  };

  return (
    <div className="space-y-8">
      {project.is_demo && <p className="rounded bg-amber-50 p-2 text-xs text-amber-900">All content in this demo project is fictional.</p>}
      {canEdit && (
        <div className="grid gap-6 lg:grid-cols-2">
          <form onSubmit={submitPaste} noValidate className="card space-y-3" aria-label="Paste notes">
            <h2 className="font-semibold">Paste notes or a transcript</h2>
            <TextInput label="Source title" value={title} onChange={setTitle} required />
            <TextArea label="Text" value={text} onChange={setText} rows={7} />
            {touched && (!title.trim() || !text.trim()) && <p role="alert" className="text-sm text-red-700">A title and some text are required.</p>}
            <button className="btn-primary" disabled={add.busy} type="submit">Add and process</button>
          </form>
          <form onSubmit={submitFile} className="card space-y-3" aria-label="Upload document">
            <h2 className="font-semibold">Upload a document</h2>
            <label htmlFor="src-file" className="block text-sm font-medium">File (TXT, Markdown, DOCX or text-based PDF)</label>
            <input id="src-file" type="file" accept=".txt,.md,.markdown,.docx,.pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="block w-full text-sm" />
            <p className="text-xs text-slate-600">Scanned/image PDFs are not OCR'd. Maximum 5 MB.</p>
            <button className="btn-primary" disabled={add.busy || !file} type="submit">Upload and process</button>
          </form>
        </div>
      )}
      {add.error && <ErrorBanner message={add.error} />}
      {retry.error && <ErrorBanner message={retry.error} />}
      {status && <p role="status" className="text-sm text-slate-800">{status}</p>}

      <Section title="Sources">
        <LoadState state={list} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No sources yet">Paste meeting notes or upload a document to begin.</EmptyState>}>
          {(d) => (
            <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
              {d.items.map((s) => (
                <li key={s.id} className="space-y-1 p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">{s.title} <StatusBadge status={s.status} /></span>
                    <span className="flex gap-2">
                      <button className="btn-secondary" onClick={() => setSelected(s.id)}>Preview</button>
                      {canEdit && (s.status === "failed" || s.status === "processed") && (
                        <button className="btn-secondary" disabled={retry.busy} onClick={() => void doRetry(s)}>
                          {s.status === "failed" ? "Retry processing" : "Reprocess"}
                        </button>
                      )}
                    </span>
                  </div>
                  {s.status_message && <p className={s.status === "failed" ? "text-red-800" : "text-amber-900"}>{s.status_message}</p>}
                  {s.flags.includes("contains_instruction_like_text") && (
                    <p className="text-amber-900">⚠ This source contains text that looks like instructions to an AI. It is treated purely as data and cannot approve or trigger anything.</p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </LoadState>
      </Section>

      {selected && (
        <Section title="Source preview" actions={<button className="btn-secondary" onClick={() => setSelected(null)}>Close preview</button>}>
          <LoadState state={preview}>
            {(d) =>
              d && (
                <div className="space-y-3">
                  <p className="text-sm text-slate-700">{d.filename} · version {d.version} · {d.chunks.length} chunk(s)</p>
                  {d.chunks.length === 0 ? (
                    <EmptyState title="No extractable text">{d.status_message || "Nothing to show."}</EmptyState>
                  ) : (
                    d.chunks.map((c) => (
                      <div key={c.id} className="card">
                        <p className="mb-1 text-xs font-medium text-slate-600">{c.location}</p>
                        <pre className="whitespace-pre-wrap text-sm">{c.text}</pre>
                      </div>
                    ))
                  )}
                </div>
              )
            }
          </LoadState>
        </Section>
      )}
    </div>
  );
}
