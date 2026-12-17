"""Issue-tracker adapters: live GitHub REST and an in-memory mock used for demos/tests."""
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import get_settings


class TrackerError(Exception):
    pass


class TrackerRateLimited(TrackerError):
    pass


class TrackerUncertain(TrackerError):
    """Request may or may not have been applied (timeout/5xx): reconcile before retrying."""


@dataclass
class CreatedIssue:
    number: int
    url: str


class IssueTracker(Protocol):
    name: str

    def validate_repository(self, repo: str) -> bool: ...
    def find_by_marker(self, repo: str, marker: str) -> CreatedIssue | None: ...
    def create_issue(self, repo: str, title: str, body: str, labels: list[str]) -> CreatedIssue: ...


REPO_RX = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")


class MockTracker:
    """Never touches the network. Test hooks: fail_on / rate_limit_after / uncertain_titles."""

    name = "mock"

    def __init__(self) -> None:
        self.issues: dict[str, list[dict]] = {}
        self.fail_titles: set[str] = set()
        self.rate_limit_after: int | None = None
        self.uncertain_titles: set[str] = set()  # create succeeds remotely but raises TrackerUncertain once
        self.create_calls = 0

    def validate_repository(self, repo: str) -> bool:
        return bool(REPO_RX.match(repo))

    def find_by_marker(self, repo: str, marker: str) -> CreatedIssue | None:
        for i in self.issues.get(repo, []):
            if marker in i["body"]:
                return CreatedIssue(i["number"], i["url"])
        return None

    def create_issue(self, repo: str, title: str, body: str, labels: list[str]) -> CreatedIssue:
        self.create_calls += 1
        if self.rate_limit_after is not None and len(self.issues.get(repo, [])) >= self.rate_limit_after:
            raise TrackerRateLimited("rate limit reached")
        if any(t in title for t in self.fail_titles):
            raise TrackerError("validation failed")
        lst = self.issues.setdefault(repo, [])
        n = len(lst) + 1
        issue = {"number": n, "url": f"https://github.example/mock/{repo}/issues/{n}", "title": title, "body": body}
        lst.append(issue)
        if any(t in title for t in self.uncertain_titles):
            self.uncertain_titles = {t for t in self.uncertain_titles if t not in title}
            raise TrackerUncertain("timeout after send")
        return CreatedIssue(n, issue["url"])


class GitHubTracker:
    """Live adapter. Token comes only from server configuration (GITHUB_TOKEN / Key Vault)."""

    name = "github"

    def __init__(self) -> None:
        s = get_settings()
        self.base = s.github_api_url.rstrip("/")
        self.h = {"Authorization": f"Bearer {s.github_token}", "Accept": "application/vnd.github+json",
                  "X-GitHub-Api-Version": "2022-11-28"}

    def _req(self, method: str, path: str, **kw) -> httpx.Response:  # noqa: ANN003
        try:
            r = httpx.request(method, self.base + path, headers=self.h, timeout=20, **kw)
        except httpx.TimeoutException as e:
            raise TrackerUncertain("GitHub timed out") from e
        except httpx.HTTPError as e:
            raise TrackerError("GitHub is unreachable") from e
        if r.status_code in (403, 429) and (r.headers.get("x-ratelimit-remaining") == "0" or r.status_code == 429):
            raise TrackerRateLimited("GitHub rate limit reached")
        if r.status_code >= 500:
            raise TrackerUncertain("GitHub server error")
        return r

    def validate_repository(self, repo: str) -> bool:
        return bool(REPO_RX.match(repo)) and self._req("GET", f"/repos/{repo}").status_code == 200

    def find_by_marker(self, repo: str, marker: str) -> CreatedIssue | None:
        r = self._req("GET", "/search/issues", params={"q": f'"{marker}" repo:{repo} in:body type:issue'})
        if r.status_code != 200:
            return None
        items = r.json().get("items", [])
        return CreatedIssue(items[0]["number"], items[0]["html_url"]) if items else None

    def create_issue(self, repo: str, title: str, body: str, labels: list[str]) -> CreatedIssue:
        r = self._req("POST", f"/repos/{repo}/issues", json={"title": title, "body": body, "labels": labels})
        if r.status_code != 201:
            raise TrackerError(f"GitHub rejected the issue ({r.status_code})")
        d = r.json()
        return CreatedIssue(d["number"], d["html_url"])


_mock = MockTracker()


def get_tracker() -> IssueTracker:
    s = get_settings()
    if s.github_mode == "live" and s.github_token:
        return GitHubTracker()
    return _mock


def mock_tracker() -> MockTracker:
    return _mock
