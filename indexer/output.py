"""Writing, checking and bundling the index the assistant searches.

index/ holds:
  manifest.json  what was built: when, from which commit, the documents and Laurier pages (with
                 fingerprints and fetch dates), the models, and any warnings for /status
  sections.json  every citable section: text, citation, label, search text
  phrases.json   [section, phrase] for each PC141 label question and "about" line
  vectors.bin    float32 vectors: one per section, then one per phrase
  bm25.json      keyword postings for the PC141 and Laurier sections

A "bundle" is the same index as one JSON text, kept in the state store under "index": it seeds
the next build (so unchanged sections aren't embedded again) and is the backup.
"""
import array
import base64
import json
import shutil
import sys
from pathlib import Path

from rag.retrieval import Corpus, postings

FORMAT = 1  # bump when the files above change shape; an older seed is then ignored
FILES = ["manifest.json", "sections.json", "phrases.json", "bm25.json", "vectors.bin"]


def vector_bytes(vectors):
    a = array.array("f", [x for v in vectors for x in v])
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


def write_index(folder, manifest, sections, phrases, vectors):
    """Writes the index to `folder` through a temporary folder, so a failed write leaves the old one."""
    folder = Path(folder)
    tmp = folder.with_name(folder.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    dump = lambda name, data: (tmp / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    dump("manifest.json", manifest)
    dump("sections.json", sections)
    dump("phrases.json", phrases)
    groups = {kind: [s["search_text"] for s in sections if s["kind"] == kind] for kind in ("pc141", "laurier")}
    dump("bm25.json", {kind: postings(texts) for kind, texts in groups.items()})
    (tmp / "vectors.bin").write_bytes(vector_bytes(vectors))
    check_index(tmp)
    if folder.exists():
        shutil.rmtree(folder)
    tmp.rename(folder)


def check_index(folder):
    """Raises ValueError if the index is unusable. Loads it exactly as the Worker does."""
    load = lambda name: json.loads(Path(folder, name).read_text(encoding="utf-8"))
    m, sections, phrases = load("manifest.json"), load("sections.json"), load("phrases.json")
    vectors = len(Path(folder, "vectors.bin").read_bytes()) // 4
    if vectors != (len(sections) + len(phrases)) * m["dim"]:
        raise ValueError(f"The new index failed its checks: vectors.bin has {vectors} numbers, not ({len(sections)} sections + {len(phrases)} phrases) x {m['dim']}")
    corpus = Corpus(folder)
    problems = []
    if m.get("format") != FORMAT:
        problems.append(f"format {m.get('format')} is not {FORMAT}")
    if not corpus.course:
        problems.append("there are no course sections (is files/ empty, or are all its PDFs unreadable?)")
    ids = [s["id"] for s in sections]
    if len(set(ids)) != len(ids):
        problems.append("section ids are not unique")
    for s in sections:
        if not (s.get("text", "").strip() and s.get("section") and s.get("title") and s.get("search_text")):
            problems.append(f"{s['id']} is missing its text, section, title or search text")
        elif s["kind"] == "pc141" and not s.get("file"):
            problems.append(f"{s['id']} has no file")
        elif s["kind"] == "laurier" and not (s.get("url", "").startswith("https://") and s.get("authority") in {"policy", "calendar", "guidance"}):
            problems.append(f"{s['id']} has no https link or authority")
    for v in corpus.course_vectors[:3] + corpus.laurier_vectors[:3]:
        if abs(sum(x * x for x in v) - 1) > 0.01:
            problems.append("vectors are not unit length")
            break
    if problems:
        raise ValueError("The new index failed its checks: " + "; ".join(problems[:10]))
    return corpus


def read_index(folder):
    """(manifest, sections, phrases, vectors) from an index folder, or None if it's missing or old."""
    folder = Path(folder)
    if not all((folder / f).exists() for f in FILES):
        return None
    load = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
    manifest = load("manifest.json")
    if manifest.get("format") != FORMAT:
        return None
    from rag.retrieval import read_vectors

    return manifest, load("sections.json"), load("phrases.json"), read_vectors(folder / "vectors.bin", manifest["dim"])


def to_bundle(folder):
    folder = Path(folder)
    load = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
    return json.dumps(
        {
            "manifest": load("manifest.json"),
            "sections": load("sections.json"),
            "phrases": load("phrases.json"),
            "vectors": base64.b64encode((folder / "vectors.bin").read_bytes()).decode(),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def from_bundle(text):
    """(manifest, sections, phrases, vectors) from a bundle, or None if it's missing or old."""
    if not text:
        return None
    b = json.loads(text)
    if b["manifest"].get("format") != FORMAT:
        return None
    a = array.array("f")
    a.frombytes(base64.b64decode(b["vectors"]))
    if sys.byteorder != "little":
        a.byteswap()
    flat, dim = a.tolist(), b["manifest"]["dim"]
    return b["manifest"], b["sections"], b["phrases"], [flat[i : i + dim] for i in range(0, len(flat), dim)]
