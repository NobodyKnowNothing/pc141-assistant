"""Reported answers as GitHub issues, so they can be read, discussed and closed on github.com.

When a student reports an answer, api.report saves it in the database as before, then opens an
issue labelled "report" in config.GITHUB_REPO. This happens only where REPORTS_GITHUB_TOKEN is set
(a fine-grained token for that one repository with Issues: Read and write), and only while the
repository is private: a report can hold a student's own words, which must not be made public.

Everything in a report comes from the visitor's browser, so the issue shows it inside code
blocks, where GitHub renders no links, mentions (@someone) or formatting.

The host passes in `request`: async (method, url, headers, body or None) -> (HTTP status, text).
"""
import json
import re
import textwrap

API = "https://api.github.com"
WIDTH = 100  # code blocks don't wrap on GitHub, so long lines are wrapped here


class GitHub:
    def __init__(self, token, request, repo):
        self.token = token
        self.request = request
        self.repo = repo

    async def call(self, method, path, body=None):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "pc141-assistant",  # GitHub rejects requests without one
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body, ensure_ascii=False)
        status, text = await self.request(method, f"{API}{path}", headers, body)
        if not 200 <= status < 300:
            raise RuntimeError(f"GitHub {method} {path}: HTTP {status}: {text[:300]}")
        return json.loads(text)

    async def open_issue(self, report):
        """Opens the report's issue. Returns what happened, for the log."""
        repo = await self.call("GET", f"/repos/{self.repo}")
        if not repo.get("private"):
            return f"not opened: {self.repo} is public, and reports can hold students' own words"
        issue = await self.call("POST", f"/repos/{self.repo}/issues", {"title": title(report), "body": body(report), "labels": ["report"]})
        return f"opened #{issue.get('number')}"


def one_line(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def title(report):
    # A zero-width space after "@", so "@someone" in a question can never mention anyone.
    return f"Report #{report['id']}: {one_line(report['question'], 100)}".replace("@", "@​")


def block(text):
    """`text` as a fenced code block that nothing inside it can close."""
    text = "\n".join(textwrap.fill(line, WIDTH, break_long_words=True, break_on_hyphens=False) or "" for line in str(text).splitlines())
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{fence}text\n{text}\n{fence}"


def numbers(value):
    """The source numbers in a claim's `sources`, ignoring anything else (the answer is untrusted)."""
    return [n for n in value if isinstance(n, int)] if isinstance(value, list) else []


def answer_text(answer):
    """The reported answer as plain text: what the student saw, claim by claim."""
    if not isinstance(answer, dict):
        return str(answer)
    lines = [f"Status: {answer.get('status')}"]
    for key, heading in (("pc141", "PC141 course rules"), ("laurier", "Laurier university-wide")):
        claims = answer.get(key) if isinstance(answer.get(key), list) else []
        if claims:
            lines += ["", f"{heading}:"]
        for i, c in enumerate(claims, start=1):
            c = c if isinstance(c, dict) else {"text": c}
            mark = "verified" if c.get("verified") else f"NOT verified: {c.get('issue') or 'no reason given'}"
            lines.append(f"{i}. {c.get('text')} {''.join(f'[{n}]' for n in numbers(c.get('sources')))} ({mark})")
            if c.get("quote"):
                lines.append(f'   Quote: "{c["quote"]}"')
    if answer.get("unverified"):
        lines += ["", f"Could not verify: {answer['unverified']}"]
    cited = {n for key in ("pc141", "laurier") if isinstance(answer.get(key), list) for c in answer[key] if isinstance(c, dict) for n in numbers(c.get("sources"))}
    sources = [s for s in answer.get("sources") or [] if isinstance(s, dict) and s.get("n") in cited]
    if sources:
        lines += ["", "Sources cited:"] + [f"[{s.get('n')}] {s.get('title')} > {s.get('section')}" for s in sources]
    return "\n".join(lines)


def body(report):
    parts = ["**Question**", block(report["question"])]
    if report.get("comment"):
        parts += ["**Student's note**", block(report["comment"])]
    parts += [
        "**The answer they saw**",
        block(answer_text(report["answer"])),
        f"Report #{report['id']}, sent {report['created']}, from the index built {report.get('index_built')}.",
        "Fix the cause (usually a PDF in `files/`), then close this issue. "
        "See *Read the answers students marked wrong* in MAINTAINING.md.",
    ]
    # Well under GitHub's 65,536 characters: api.report caps the answer at config.MAX_REPORT_CHARS.
    return "\n\n".join(parts)
