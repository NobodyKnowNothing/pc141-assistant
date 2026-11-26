"""Retrieval on the fixture corpus: keyword, vector and reranker rankings fused."""
import math
import random
import re
from collections import Counter

from rag import Corpus, answer
from rag.retrieval import BM25, expand_query, rrf, stem, tokenize

from .conftest import FakeModels, run


def test_stemming_bm25_fusion_and_query_expansion():
    assert [stem(w) for w in ["missed", "missing", "labs", "submitted", "classes", "policies"]] == ["miss", "miss", "lab", "submit", "class", "policy"]
    bm = BM25.of(["Attendance and makeup policy for missed labs", "Logarithmic scale and orders of magnitude", "Plagiarism policy"])
    assert bm.rank("What if I miss a lab?")[0][0] == 0
    assert bm.rank("unrelated words") == []
    assert rrf([[(2, 9), (0, 5)], [(0, 1), (1, 0.5)]]) == [0, 2, 1]
    assert "AI-based systems" in expand_query("Can I use ChatGPT?")
    assert expand_query("When is reading week?") == "When is reading week?"


def test_precomputed_postings_rank_exactly_like_scoring_every_text():
    rng = random.Random(1)
    words = "lab miss attendance grade zero plagiarism tutorial room week exam deferred policy late".split()
    texts = [" ".join(rng.choices(words, k=rng.randint(3, 30))) for _ in range(60)]
    docs = [Counter(tokenize(t)) for t in texts]
    lengths = [sum(d.values()) for d in docs]
    avg, df = sum(lengths) / len(docs), Counter(w for d in docs for w in d)

    def naive(query, k1=1.5, b=0.75):
        scored = []
        for i, d in enumerate(docs):
            s = sum(math.log((len(docs) - df[w] + 0.5) / (df[w] + 0.5) + 1) * d[w] * (k1 + 1) / (d[w] + k1 * (1 - b + b * lengths[i] / avg)) for w in set(tokenize(query)) if d.get(w))
            if s > 0:
                scored.append((i, s))
        return sorted(scored, key=lambda x: -x[1])

    bm = BM25.of(texts)
    for q in ["missed lab", "deferred exam policy", "late plagiarism zero grade", "nothing here"]:
        got, want = bm.rank(q), naive(q)
        assert [i for i, _ in got] == [i for i, _ in want]
        assert all(abs(a - b) < 1e-9 for (_, a), (_, b) in zip(got, want))


def test_search_numbers_course_sections_first_then_related_laurier_sections(built):
    out, _, _ = built
    corpus = Corpus(out)
    found = run(corpus.search("What happens if I miss a lab?", FakeModels()))
    assert [s["n"] for s in found] == list(range(1, len(found) + 1))
    assert found[0]["section"] == "Attendance"
    kinds = [s["kind"] for s in found]
    assert kinds == sorted(kinds, key=lambda k: k != "pc141")


def test_an_announcements_opening_text_travels_with_its_subsection(built):
    out, _, _ = built
    corpus = Corpus(out)
    by = {c["section"]: c for c in corpus.chunks}
    [schedule] = corpus.with_intros([by["Announcements > Schedule"]])
    assert schedule["intro"] == "Labs are held on alternate weeks in Room N2089."
    # Not when the opening section was found itself.
    assert "intro" not in corpus.with_intros([by["Announcements"], by["Announcements > Schedule"]])[1]


def test_laurier_sections_the_reranker_rejects_are_left_out(built):
    out, _, _ = built
    found = run(Corpus(out).search("post-lab tasks weight", FakeModels()))
    assert not [s for s in found if s["kind"] == "laurier"]


def test_answer_checks_the_models_claims_and_retrieve_only_skips_the_model(built):
    out, _, _ = built
    corpus = Corpus(out)
    reply = {"status": "answered", "pc141": [{"text": "Plagiarism earns a zero on the lab.", "quote": "Plagiarism will result in a grade of zero on the affected lab.", "sources": [1]}], "laurier": [], "unverified": ""}
    models = FakeModels(reply=reply)
    out = run(answer("What is the penalty for plagiarism?", corpus, models))
    cited = out["sources"][0]
    assert cited["section"] == "Plagiarism Policy" and out["status"] == "answered" and out["pc141"][0]["verified"]
    assert "search_text" not in cited and "label" not in cited
    models = FakeModels(reply=reply)
    out = run(answer("What is the penalty for plagiarism?", corpus, models, retrieve_only=True))
    assert models.calls["generate"] == 0 and "status" not in out


def test_the_label_reaches_the_model_as_an_index_note_outside_the_quotable_text(built):
    from rag.prompt import user_message

    out, _, _ = built
    section = next(c for c in Corpus(out).chunks if c["section"] == "4 Summary")
    msg = user_message("marking scheme?", [{"n": 1, **section}])
    assert "(Index note: About 4 Summary.)\nItem Weight" in msg
