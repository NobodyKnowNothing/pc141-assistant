"""Give every PC141 section a semantic label, so retrieval matches what a section is *about*,
not only the words it happens to contain.

A section's own words often miss how students ask about it: the lab manual's "4 Summary" is just
a table ("Item ... Weight (%) ... In-lab Tasks 0 40"), so "marking scheme?" shares no word with it
and lexical, vector and reranker scores all pass it by. An LLM reads each section with its document
title, section path and the document's outline, and writes:

  about      what the section is and what it applies to, in plain words ("the marking scheme for
             the Estimation and Bounding lab: how each part of the lab is weighted")
  questions  questions a student might type that the section answers
  terms      everyday words and synonyms for its topic that the text itself does not use

These go into the section's search text (what BM25, the embeddings and the reranker read), and
each question gets its own vector. The model answering a question sees only `about`, marked as a
description it may not quote.

Labels are kept in the state store under "labels" (Workers KV, or state/ locally), keyed by the
section's content, so only new or changed sections call the model. They are saved every few
sections, so a build that stops partway (the daily allowance ran out, say) keeps what it paid for.
At most config.MAX_LABELS_PER_BUILD sections are labelled per build; the rest are searchable
unlabelled and get their labels in a later build.
"""
import asyncio
import hashlib
import json

from models import OutOfQuota

PROMPT_VERSION = 1  # bump when PROMPT changes, so every section is labelled again
SAVE_EVERY = 8  # labels between saves to the store
PARALLEL = 4  # label requests at a time

PROMPT = """You label sections of course documents for a search index used by students of PC141, a first-year physics course at Wilfrid Laurier University. Students type short, informal questions ("marking scheme?", "can I use my phone in lab", "what if I'm sick"), and the index must find the section that answers them even when the section uses different words.

You get one section with its document title, its place in the document and the document's outline. Reply with a JSON object:
- "about": one or two plain sentences saying what this section is and what it applies to (which document, lab or tutorial). Name the kind of information it holds in the words a student would use: for example a table of item weights at the end of a lab manual is "the marking scheme for this lab: how much each part of the lab is worth"; a list of allowed items is "what students may bring or use".
- "questions": 3 to 6 short questions a student might ask that this section answers, phrased the way students talk.
- "terms": 4 to 12 everyday words or synonyms for this topic that the section's text does not already use.

Rules: describe only what the section contains. Never add numbers, dates, names, rules or facts that are not in the text, and do not guess at missing details. If the section is a title page, table of contents, list of figures or other front matter, say so in "about" and give questions about finding the document only."""

SCHEMA = {
    "type": "object",
    "properties": {
        "about": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "string"}},
        "terms": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["about", "questions", "terms"],
}



def outline(chunks, source):
    seen = []
    for c in chunks:
        if c["file"] == source and c["section"] not in seen:
            seen.append(c["section"])
    return "\n".join(f"- {s}" for s in seen)


def cache_key(chunk, model):
    raw = json.dumps([model, PROMPT_VERSION, chunk["title"], chunk["section"], chunk["text"]])
    return hashlib.sha256(raw.encode()).hexdigest()


async def label(models, chunk, doc_outline):
    user = f"Document: {chunk['title']}\nSection: {chunk['section']}\n\nDocument outline:\n{doc_outline}\n\nSection text:\n{chunk['text']}"
    for attempt in range(3):
        try:
            out = await models.generate(PROMPT, user, SCHEMA, temperature=0.2, max_tokens=600)
            out = json.loads(out) if isinstance(out, str) else out
            return {
                "about": str(out["about"]).strip(),
                "questions": [str(q).strip() for q in out["questions"] if str(q).strip()][:6],
                "terms": [str(t).strip() for t in out["terms"] if str(t).strip()][:12],
            }
        except OutOfQuota:
            raise
        except Exception as e:  # malformed JSON or a transient model error: try again
            if attempt == 2:
                raise RuntimeError(f"{chunk['id']}: {e}") from e


async def add_labels(chunks, models, store, cap):
    """Sets `label` on each chunk that has one (from the store, or newly made). Returns warnings."""
    model = models.name["generate"]
    saved = json.loads(await store.get("labels") or "{}")
    labels = dict(saved)
    todo = [c for c in chunks if cache_key(c, model) not in labels]
    warnings = []
    if len(todo) > cap:
        warnings.append(f"{len(todo)} sections need labels; {cap} are labelled per build, so the rest will be labelled by the next builds (they can be found meanwhile, less reliably).")
        todo = todo[:cap]

    async def save():
        nonlocal saved
        if labels != saved:
            await store.put("labels", json.dumps(labels, ensure_ascii=False))
            saved = dict(labels)

    try:
        for start in range(0, len(todo), SAVE_EVERY):
            batch = todo[start : start + SAVE_EVERY]
            limit = asyncio.Semaphore(PARALLEL)

            async def one(c):
                async with limit:
                    try:
                        labels[cache_key(c, model)] = await label(models, c, outline(chunks, c["file"]))
                        print(f"  labelled {c['id']}: {labels[cache_key(c, model)]['about'][:80]}", flush=True)
                    except RuntimeError as e:
                        warnings.append(f"Couldn't label {c['id']} ({e}); it will be tried again in the next build.")

            await asyncio.gather(*map(one, batch))
            await save()
    except OutOfQuota:
        warnings.append("The daily Workers AI allowance ran out while labelling; the remaining sections will be labelled in the next build.")
    # Keep only labels of current sections (and those just made), so the store doesn't grow forever.
    current = {cache_key(c, model) for c in chunks}
    labels = {k: v for k, v in labels.items() if k in current}
    await save()
    for c in chunks:
        if lab := labels.get(cache_key(c, model)):
            c["label"] = lab
    return warnings


def search_text(chunk):
    """What BM25, the embeddings and the reranker read: heading, label and section text."""
    lab = chunk.get("label")
    if not lab:
        return f"{chunk['title']} | {chunk['section']}\n{chunk['text']}"
    return "\n".join(
        [
            f"{chunk['title']} | {chunk['section']}",
            f"About: {lab['about']}",
            f"Answers: {' '.join(lab['questions'])}",
            f"Terms: {', '.join(lab['terms'])}",
            chunk["text"],
        ]
    )
