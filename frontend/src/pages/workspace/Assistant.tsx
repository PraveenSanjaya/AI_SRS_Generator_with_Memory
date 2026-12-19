import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { Badge, EmptyState, ErrorBanner, LoadState, Section } from "../../components/ui";
import { api } from "../../lib/api";
import { useAction, useLoad } from "../../lib/hooks";
import type { WsProps } from "../Workspace";

interface Msg {
  role: "user" | "assistant" | "system";
  content: string;
  at: string;
}

interface Citation {
  source_title: string;
  location: string;
  quote: string;
}

interface ChatTurnResponse {
  user_message: Msg;
  assistant_message: Msg;
  citations: Citation[];
  suggested_followups: string[];
  created_requirements: { id: string; display_id: string; title: string; status: string }[];
  created_decisions: { id: string; display_id: string; statement: string; approval_state: string }[];
  context_used_chars: number;
  truncated: boolean;
  mock_ai: boolean;
}

const STARTER_PROMPTS = [
  "What conflicts are open?",
  "What clarification questions are open?",
  "Summarize approved decisions",
  "Add requirement: Users must receive email alerts when a reservation is confirmed.",
];

export default function Assistant({ pid, canEdit, refreshProject }: WsProps) {
  const history = useLoad(() => api.get<{ items: Msg[] }>(`/api/projects/${pid}/messages?limit=50`), [pid]);
  const [input, setInput] = useState("");
  const [citationsByIdx, setCitationsByIdx] = useState<Record<number, Citation[]>>({});
  const [actionsByIdx, setActionsByIdx] = useState<Record<number, { reqs: ChatTurnResponse["created_requirements"]; decs: ChatTurnResponse["created_decisions"] }>>({});
  const [followups, setFollowups] = useState<string[]>(STARTER_PROMPTS);
  const [localMsgs, setLocalMsgs] = useState<Msg[] | null>(null);
  const [meta, setMeta] = useState<{ chars: number; truncated: boolean } | null>(null);
  const send = useAction();
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const messages = localMsgs ?? history.data?.items ?? [];

  useEffect(() => {
    setLocalMsgs(null);
    setCitationsByIdx({});
    setActionsByIdx({});
    setFollowups(STARTER_PROMPTS);
    setMeta(null);
  }, [pid]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages.length]);

  const submitText = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || !canEdit || send.busy) return;
    setInput("");
    const res = await send.run(() => api.post<ChatTurnResponse>(`/api/projects/${pid}/chat`, { message: trimmed }));
    if (res) {
      const next = [...messages, res.user_message, res.assistant_message];
      const botIdx = next.length - 1;
      setLocalMsgs(next);
      if (res.citations.length) setCitationsByIdx((m) => ({ ...m, [botIdx]: res.citations }));
      if (res.created_requirements.length || res.created_decisions.length) {
        setActionsByIdx((m) => ({ ...m, [botIdx]: { reqs: res.created_requirements, decs: res.created_decisions } }));
        await refreshProject();
      }
      if (res.suggested_followups.length) setFollowups(res.suggested_followups);
      setMeta({ chars: res.context_used_chars, truncated: res.truncated });
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void submitText(input);
  };

  return (
    <div className="space-y-6">
      <Section
        title="AI Project Assistant"
        actions={
          meta && (
            <span className="text-xs text-slate-500">
              Context budget used: {meta.chars.toLocaleString()} chars{meta.truncated ? " (trimmed)" : ""}
            </span>
          )
        }
      >
        <p className="text-sm text-slate-600">
          Ask questions grounded in your uploaded sources and approved project memory, or type{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">add requirement: ...</code> or{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">decision: ...</code> to draft items directly into the project.
        </p>

        <div className="card flex flex-col gap-4 p-0 overflow-hidden">
          <div className="max-h-[28rem] min-h-[16rem] space-y-4 overflow-y-auto p-5 bg-slate-50/60" aria-live="polite">
            <LoadState state={history}>
              {() =>
                messages.length === 0 ? (
                  <EmptyState title="Start a conversation">
                    Ask about your uploaded notes, open conflicts, or approved decisions — or click a suggested prompt below.
                  </EmptyState>
                ) : (
                  messages.map((m, idx) => {
                    const isUser = m.role === "user";
                    const cites = citationsByIdx[idx] ?? [];
                    const acts = actionsByIdx[idx];
                    return (
                      <div key={`${idx}-${m.at}`} className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
                        <div
                          className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm shadow-sm ${
                            isUser
                              ? "bg-brand-600 text-white"
                              : "border border-slate-200 bg-white text-slate-800"
                          }`}
                        >
                          <div className="mb-1 flex items-center justify-between gap-3 text-[11px] opacity-75">
                            <span className="font-semibold">{isUser ? "You" : "SRS Assistant"}</span>
                            <span>{new Date(m.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                          </div>
                          <p className="whitespace-pre-wrap leading-relaxed">{m.content}</p>
                          {acts && (acts.reqs.length > 0 || acts.decs.length > 0) && (
                            <div className="mt-2.5 flex flex-wrap gap-2 border-t border-slate-100 pt-2">
                              {acts.reqs.map((r) => (
                                <Link key={r.id} to={`/projects/${pid}/requirements`} className="rounded-md bg-emerald-50 px-2 py-1 text-xs font-medium text-emerald-800 hover:bg-emerald-100">
                                  Draft {r.display_id} created →
                                </Link>
                              ))}
                              {acts.decs.map((d) => (
                                <Link key={d.id} to={`/projects/${pid}/memory`} className="rounded-md bg-blue-50 px-2 py-1 text-xs font-medium text-blue-800 hover:bg-blue-100">
                                  Proposed {d.display_id} recorded →
                                </Link>
                              ))}
                            </div>
                          )}
                          {cites.length > 0 && (
                            <div className="mt-2.5 space-y-1.5 border-t border-slate-100 pt-2">
                              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Source citations</p>
                              <div className="flex flex-wrap gap-1.5">
                                {cites.map((c, ci) => (
                                  <span key={ci} title={c.quote} className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700">
                                    <Badge tone="blue">{c.source_title}</Badge>
                                    <span className="text-slate-500">{c.location}</span>
                                  </span>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })
                )
              }
            </LoadState>
            <div ref={bottomRef} />
          </div>

          {canEdit && (
            <div className="border-t border-slate-200 bg-white p-4 space-y-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs text-slate-500">Try asking:</span>
                {followups.map((q) => (
                  <button
                    key={q}
                    type="button"
                    disabled={send.busy}
                    className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700"
                    onClick={() => void submitText(q)}
                  >
                    {q}
                  </button>
                ))}
              </div>
              {send.error && <ErrorBanner message={send.error} />}
              <form onSubmit={onSubmit} className="flex gap-2">
                <label htmlFor="chat-input" className="sr-only">Message to AI Assistant</label>
                <input
                  id="chat-input"
                  className="input flex-1"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="Ask about your documents, memory, conflicts, or type 'add requirement: ...'"
                  disabled={send.busy}
                />
                <button className="btn-primary shrink-0" type="submit" disabled={!input.trim() || send.busy}>
                  {send.busy ? "Thinking…" : "Send"}
                </button>
              </form>
            </div>
          )}
        </div>
      </Section>
    </div>
  );
}
