import { Link, Navigate, useParams } from "react-router-dom";

import { Badge, ErrorBanner, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { useLoad } from "../lib/hooks";
import type { Project, Role } from "../lib/types";
import Assistant from "./workspace/Assistant";
import Clarifications from "./workspace/Clarifications";
import Integrations from "./workspace/Integrations";
import Memory from "./workspace/Memory";
import Overview from "./workspace/Overview";
import Requirements from "./workspace/Requirements";
import Settings from "./workspace/Settings";
import Sources from "./workspace/Sources";
import Srs from "./workspace/Srs";

export interface WsProps {
  pid: string;
  project: Project;
  role: Role;
  canEdit: boolean;
  refreshProject: () => Promise<void>;
}

const TABS: { key: string; label: string; Comp: (p: WsProps) => JSX.Element }[] = [
  { key: "overview", label: "Overview", Comp: Overview },
  { key: "sources", label: "Sources", Comp: Sources },
  { key: "requirements", label: "Requirements", Comp: Requirements },
  { key: "assistant", label: "AI Assistant", Comp: Assistant },
  { key: "clarifications", label: "Clarifications", Comp: Clarifications },
  { key: "memory", label: "Memory & decisions", Comp: Memory },
  { key: "srs", label: "SRS versions", Comp: Srs },
  { key: "integrations", label: "Integrations", Comp: Integrations },
  { key: "settings", label: "Settings", Comp: Settings },
];

function tabBadge(key: string, p: Project): { text: string; cls: string } | null {
  if (key === "sources" && p.source_count > 0) return { text: String(p.source_count), cls: "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100" };
  if (key === "requirements") {
    if (p.open_conflicts > 0) return { text: `${p.requirement_total} · !${p.open_conflicts}`, cls: "bg-red-100 text-red-900 dark:bg-red-950 dark:text-red-200" };
    if (p.requirement_total > 0) return { text: String(p.requirement_total), cls: "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100" };
  }
  if (key === "clarifications" && p.open_questions > 0) return { text: String(p.open_questions), cls: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200" };
  if (key === "srs" && p.latest_srs) return { text: `v${p.latest_srs.version}`, cls: "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200" };
  return null;
}

function nextAction(p: Project): { label: string; tab: string } {
  const approved = p.requirements.approved ?? 0;
  if (p.source_count === 0) return { label: "Add first source →", tab: "sources" };
  if (p.open_conflicts > 0) return { label: `Resolve ${p.open_conflicts} conflict(s) →`, tab: "requirements" };
  if (p.open_questions > 0) return { label: `Answer ${p.open_questions} question(s) →`, tab: "clarifications" };
  if (approved === 0) return { label: "Approve requirements →", tab: "requirements" };
  if (!p.latest_srs) return { label: "Generate SRS draft →", tab: "srs" };
  return { label: "View & export SRS →", tab: "srs" };
}

export default function Workspace() {
  const { projectId = "", tab = "overview" } = useParams();
  const state = useLoad(() => api.get<Project>(`/api/projects/${projectId}`), [projectId]);
  const active = TABS.find((t) => t.key === tab);
  if (!active) return <Navigate to={`/projects/${projectId}`} replace />;
  if (state.error && !state.data) {
    return (
      <div className="space-y-3">
        <ErrorBanner message={state.error.status === 404 ? "Project not found, or you do not have access to it." : state.error.message} onRetry={() => void state.reload()} />
        <Link to="/" className="text-sm text-brand-700 underline">Back to projects</Link>
      </div>
    );
  }
  if (!state.data) return <Spinner label="Loading project" />;
  const p = state.data;
  const role = p.role ?? "viewer";
  const props: WsProps = { pid: projectId, project: p, role, canEdit: role !== "viewer", refreshProject: state.reload };
  const Comp = active.Comp;
  const cta = nextAction(p);

  return (
    <div className="space-y-5">
      <div className="card flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link to="/" className="text-xs font-medium text-brand-700 hover:underline">← All projects</Link>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">{p.name}</h1>
            <Badge tone="slate">{role}</Badge>
            {p.is_demo && <Badge tone="blue">fictional demo</Badge>}
            {p.archived && <Badge tone="amber">archived</Badge>}
          </div>
          {p.goals && <p className="mt-1.5 max-w-3xl text-sm text-slate-600">{p.goals}</p>}
        </div>
        {cta.tab !== active.key && (
          <Link to={`/projects/${projectId}/${cta.tab}`} className="btn-primary shrink-0">
            {cta.label}
          </Link>
        )}
      </div>

      <nav aria-label="Project sections" className="overflow-x-auto rounded-xl border border-slate-200 bg-white px-2 shadow-sm">
        <ul className="flex min-w-max gap-1">
          {TABS.map((t) => {
            const badge = tabBadge(t.key, p);
            const isCurrent = t.key === active.key;
            return (
              <li key={t.key}>
                <Link
                  to={`/projects/${projectId}/${t.key}`}
                  aria-label={t.label}
                  aria-current={isCurrent ? "page" : undefined}
                  className={`flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-3 text-sm font-medium transition-colors ${
                    isCurrent ? "border-brand-600 text-brand-700" : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900"
                  }`}
                >
                  <span>{t.label}</span>
                  {badge && (
                    <span aria-hidden="true" className={`rounded-full px-1.5 py-0.5 text-[11px] font-semibold leading-none ${badge.cls}`}>
                      {badge.text}
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      <Comp {...props} />
    </div>
  );
}
