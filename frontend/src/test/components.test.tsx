import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LoadState } from "../components/ui";
import { ApiError } from "../lib/api";
import { useLoad } from "../lib/hooks";
import type { IssueDraft, Question, Requirement, SrsVersionSummary } from "../lib/types";
import { NewProjectForm } from "../pages/Dashboard";
import { IssuePreview } from "../pages/workspace/Integrations";
import { QuestionCard } from "../pages/workspace/Clarifications";
import { RequirementCard } from "../pages/workspace/Requirements";
import { VersionSelect } from "../pages/workspace/Srs";

type Fetch = (url: string, init?: RequestInit) => Promise<Response>;
const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
let fetchMock: ReturnType<typeof vi.fn<Fetch>>;
beforeEach(() => {
  fetchMock = vi.fn<Fetch>();
  vi.stubGlobal("fetch", fetchMock);
});

const req = (over: Partial<Requirement> = {}): Requirement => ({
  id: "r1", display_id: "FR-001", title: "Book a table", description: "Customers can book tables.", type: "functional", priority: "medium",
  status: "draft", origin: "source_statement", actors: ["Customer"], acceptance_criteria: [], assumptions: [], revision: 1, open_conflicts: 0,
  evidence: [{ chunk_id: "c1", quote: "Customers can book tables", source_title: "Kickoff notes", location: "line 3" }], ...over,
});

describe("project form validation", () => {
  it("blocks submit and shows an error when the name is empty", async () => {
    const onCreated = vi.fn();
    render(<NewProjectForm onCreated={onCreated} />);
    await userEvent.click(screen.getByRole("button", { name: /create project/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Project name is required");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(onCreated).not.toHaveBeenCalled();
  });
  it("posts a valid project", async () => {
    fetchMock.mockImplementation(() => json({ id: "p1", name: "X" }, 201));
    const onCreated = vi.fn();
    render(<NewProjectForm onCreated={onCreated} />);
    await userEvent.type(screen.getByLabelText("Project name"), "Cafe app");
    await userEvent.click(screen.getByRole("button", { name: /create project/i }));
    await waitFor(() => expect(onCreated).toHaveBeenCalled());
    expect(JSON.parse(fetchMock.mock.calls[0][1]?.body as string).name).toBe("Cafe app");
  });
  it("surfaces server errors", async () => {
    fetchMock.mockImplementation(() => json({ error: { code: "validation_error", message: "Request validation failed" } }, 422));
    render(<NewProjectForm onCreated={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Project name"), "X");
    await userEvent.click(screen.getByRole("button", { name: /create project/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Request validation failed");
  });
});

function Probe({ fn }: { fn: () => Promise<string[]> }) {
  const state = useLoad(fn, []);
  return <LoadState state={state} isEmpty={(d) => d.length === 0} empty={<p>Nothing here yet</p>}>{(d) => <ul>{d.map((x) => <li key={x}>{x}</li>)}</ul>}</LoadState>;
}
describe("loading, empty, error and retry states", () => {
  it("shows loading, then data", async () => {
    render(<Probe fn={() => Promise.resolve(["alpha"])} />);
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
    expect(await screen.findByText("alpha")).toBeInTheDocument();
  });
  it("shows an empty state", async () => {
    render(<Probe fn={() => Promise.resolve([])} />);
    expect(await screen.findByText("Nothing here yet")).toBeInTheDocument();
  });
  it("shows an error and recovers on retry", async () => {
    const fn = vi.fn().mockRejectedValueOnce(new ApiError(503, "x", "Server unavailable")).mockResolvedValue(["recovered"]);
    render(<Probe fn={fn} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Server unavailable");
    await userEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText("recovered")).toBeInTheDocument();
    expect(fn).toHaveBeenCalledTimes(2);
  });
});

describe("requirement editing and approval", () => {
  it("shows evidence, status and ID", () => {
    render(<ul><RequirementCard r={req()} pid="p" canEdit onChanged={vi.fn()} /></ul>);
    expect(screen.getByText("FR-001")).toBeInTheDocument();
    expect(screen.getByText(/Kickoff notes · line 3/)).toBeInTheDocument();
    expect(screen.getByText(/“Customers can book tables”/)).toBeInTheDocument();
  });
  it("approves via the API and notifies the parent", async () => {
    fetchMock.mockImplementation(() => json(req({ status: "approved" })));
    const onChanged = vi.fn().mockResolvedValue(undefined);
    render(<ul><RequirementCard r={req()} pid="p" canEdit onChanged={onChanged} /></ul>);
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(fetchMock.mock.calls[0][0]).toBe("/api/projects/p/requirements/r1/approve");
  });
  it("validates edits and sends the patch", async () => {
    fetchMock.mockImplementation(() => json(req()));
    const onChanged = vi.fn().mockResolvedValue(undefined);
    render(<ul><RequirementCard r={req()} pid="p" canEdit onChanged={onChanged} /></ul>);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const title = screen.getByLabelText("Title");
    await userEvent.clear(title);
    await userEvent.type(title, "No");
    await userEvent.click(screen.getByRole("button", { name: /save changes/i }));
    expect(screen.getByRole("alert")).toHaveTextContent("at least 3 characters");
    expect(fetchMock).not.toHaveBeenCalled();
    await userEvent.type(title, "w booking flow");
    await userEvent.type(screen.getByLabelText(/acceptance criteria/i), "Confirmation shown");
    await userEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    const body = JSON.parse(fetchMock.mock.calls[0][1]?.body as string);
    expect(body.title).toBe("Now booking flow");
    expect(body.acceptance_criteria).toEqual(["Confirmation shown"]);
  });
  it("viewers get no action buttons; conflict badge is shown", () => {
    render(<ul><RequirementCard r={req({ open_conflicts: 1 })} pid="p" canEdit={false} onChanged={vi.fn()} /></ul>);
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByText("conflict")).toBeInTheDocument();
  });
  it("shows an API error when approval is blocked", async () => {
    fetchMock.mockImplementation(() => json({ error: { code: "open_conflict", message: "Resolve the open conflict(s) first" } }, 409));
    render(<ul><RequirementCard r={req()} pid="p" canEdit onChanged={vi.fn()} /></ul>);
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Resolve the open conflict");
  });
});

describe("clarification answers", () => {
  const q: Question = { id: "q1", question: "What is the cancellation deadline?", why_it_matters: "Cannot be tested otherwise", status: "open", critical: true, requirement_display_id: "FR-004", answer: null };
  it("requires an answer, then saves it", async () => {
    fetchMock.mockImplementation(() => json({ warning: null, decision: "DEC-001", conflicts: [] }));
    const onChanged = vi.fn().mockResolvedValue(undefined);
    render(<ul><QuestionCard q={q} pid="p" canEdit onChanged={onChanged} /></ul>);
    expect(screen.getByText(/Cannot be tested otherwise/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /save answer/i }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter an answer");
    await userEvent.type(screen.getByLabelText("Your answer"), "2 hours before");
    await userEvent.click(screen.getByRole("button", { name: /save answer/i }));
    expect(await screen.findByText(/Recorded decision DEC-001/)).toBeInTheDocument();
    expect(JSON.parse(fetchMock.mock.calls[0][1]?.body as string)).toEqual({ answer: "2 hours before" });
    expect(onChanged).toHaveBeenCalled();
  });
  it("can defer a question", async () => {
    fetchMock.mockImplementation(() => json({}));
    render(<ul><QuestionCard q={q} pid="p" canEdit onChanged={vi.fn().mockResolvedValue(undefined)} /></ul>);
    await userEvent.click(screen.getByRole("button", { name: "Defer" }));
    await waitFor(() => expect(fetchMock.mock.calls[0][0]).toBe("/api/projects/p/clarifications/q1/defer"));
  });
});

describe("SRS version selection", () => {
  it("lists versions and reports the selected one", async () => {
    const versions: SrsVersionSummary[] = [
      { id: "v2", document_id: "d", version: 2, status: "draft", change_note: "edit", override_reason: "" },
      { id: "v1", document_id: "d", version: 1, status: "approved", change_note: "", override_reason: "" },
    ];
    const onChange = vi.fn();
    render(<VersionSelect versions={versions} value="v2" onChange={onChange} label="Version" />);
    const select = screen.getByLabelText("Version");
    expect(within(select).getAllByRole("option")).toHaveLength(2);
    await userEvent.selectOptions(select, "v1");
    expect(onChange).toHaveBeenCalledWith("v1");
  });
});

describe("integration preview and confirmation", () => {
  const drafts: IssueDraft[] = [{ requirement_id: "r1", ref: "FR-001", title: "[FR-001] Book a table", body: "Body text", labels: ["requirement"], already_created: null }];
  it("keeps the create button disabled until the user explicitly confirms", async () => {
    const onCreate = vi.fn();
    const Wrapper = () => {
      const [c, setC] = useState(false);
      return <IssuePreview drafts={drafts} repo="acme/app" selectedCount={1} confirmed={c} onConfirm={setC} onCreate={onCreate} busy={false} results={null} />;
    };
    render(<MemoryRouter><Wrapper /></MemoryRouter>);
    expect(screen.getByText(/Preview only/)).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: /create issues/i });
    expect(btn).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: /I confirm/i }));
    expect(btn).toBeEnabled();
    await userEvent.click(btn);
    expect(onCreate).toHaveBeenCalledTimes(1);
  });
  it("shows partial failure and retry states", () => {
    render(<IssuePreview drafts={drafts} repo="acme/app" selectedCount={2} confirmed onConfirm={vi.fn()} onCreate={vi.fn()} busy={false}
      results={{ overall: "partial", results: [
        { requirement_id: "r1", ref: "FR-001", status: "created", number: 7, url: "https://x/7" },
        { requirement_id: "r2", ref: "FR-002", status: "retry", error: "GitHub rate limit reached; retry later" },
      ] }} />);
    expect(screen.getByText("partial")).toBeInTheDocument();
    expect(screen.getByText(/rate limit reached/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "#7" })).toHaveAttribute("href", "https://x/7");
    expect(screen.getByText(/retry only those/)).toBeInTheDocument();
  });
});
