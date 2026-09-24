"""Docs must not point at things that moved or were deleted: every relative
Markdown link resolves, every referenced script/module path exists, and every
page is reachable from its index. Cheap, needs no data."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
DOC_FILES = [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "ROADMAP.md", *sorted((ROOT / "docs").rglob("*.md"))]

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
CODE_PATH = re.compile(r"`((?:scripts|src/transport|tests|docs)/[A-Za-z0-9_./\-]+)`")
FENCE = re.compile(r"```.*?```", re.DOTALL)


def _text(path):
    return FENCE.sub("", path.read_text(encoding="utf-8"))


def _rel(path):
    return path.relative_to(ROOT).as_posix()


def test_every_relative_markdown_link_resolves():
    broken = []
    for doc in DOC_FILES:
        for target in LINK.findall(_text(doc)):
            if re.match(r"^(https?:|mailto:|#)", target):
                continue
            path = (doc.parent / target.split("#")[0]).resolve()
            if not path.exists():
                broken.append(f"{_rel(doc)} -> {target}")
    assert not broken, "broken links:\n" + "\n".join(broken)


def test_every_backticked_script_module_or_doc_path_exists():
    missing = []
    for doc in DOC_FILES:
        for path in CODE_PATH.findall(_text(doc)):
            if not (ROOT / path.rstrip("/")).exists():
                missing.append(f"{_rel(doc)} mentions {path}")
    assert not missing, "paths that do not exist:\n" + "\n".join(missing)


def test_every_decision_record_is_in_the_decision_index():
    index = (ROOT / "docs" / "decisions" / "README.md").read_text(encoding="utf-8")
    records = sorted(p.name for p in (ROOT / "docs" / "decisions").glob("[0-9][0-9][0-9][0-9]-*.md"))
    assert records, "no decision records found"
    assert [r for r in records if r not in index] == []


def test_every_docs_page_is_linked_from_the_docs_index():
    index = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    pages = [p for p in (ROOT / "docs").rglob("*.md") if p.parent != ROOT / "docs"]
    not_linked = []
    for page in pages:
        rel = page.relative_to(ROOT / "docs").as_posix()
        if page.parent == ROOT / "docs" / "decisions" and page.name != "README.md":
            continue  # covered by the decision index test
        if rel not in index and (rel[: -len("README.md")] if rel.endswith("README.md") else rel) not in index:
            not_linked.append(rel)
    assert not not_linked, f"not linked from docs/README.md: {not_linked}"


def test_agent_entry_files_exist_and_stay_short():
    assert (ROOT / "CLAUDE.md").read_text(encoding="utf-8").strip() == "@AGENTS.md"
    assert len((ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()) <= 150
