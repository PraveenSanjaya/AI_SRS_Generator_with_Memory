import { Link, Navigate, useParams } from "react-router-dom";

import { ErrorBanner, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { useLoad } from "../lib/hooks";
import type { Project, Role } from "../lib/types";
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
  { key: "clarifications", label: "Clarifications", Comp: Clarifications },
  { key: "memory", label: "Memory & decisions", Comp: Memory },
  { key: "srs", label: "SRS versions", Comp: Srs },
  { key: "integrations", label: "Integrations", Comp: Integrations },
  { key: "settings", label: "Settings", Comp: Settings },
];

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
  return (
    <div className="space-y-4">
      <div>
        <Link to="/" className="text-sm text-brand-700 underline">← Projects</Link>
        <h1 className="mt-1 text-2xl font-semibold">{p.name}</h1>
        <p className="text-sm text-slate-700">
          Your role: <strong>{role}</strong>
          {p.archived && " · archived"}
          {p.is_demo && " · fictional demo content"}
        </p>
      </div>
      <nav aria-label="Project sections" className="overflow-x-auto border-b border-slate-300">
        <ul className="flex min-w-max gap-1">
          {TABS.map((t) => (
            <li key={t.key}>
              <Link
                to={`/projects/${projectId}/${t.key}`}
                aria-current={t.key === active.key ? "page" : undefined}
                className={`block whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${t.key === active.key ? "border-brand-600 text-brand-700" : "border-transparent text-slate-700 hover:text-slate-900"}`}
              >
                {t.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <Comp {...props} />
    </div>
  );
}
