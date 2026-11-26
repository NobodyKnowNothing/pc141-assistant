"""Finding the sections that answer a question.

Each kind of source is ranked three ways and the rankings are fused (reciprocal rank fusion):
BM25 keyword search, embedding similarity, and a cross-encoder reranker. A section that several
rankings place high wins, so no single model's quirks with a wording decide the answer.

PC141 sections are also matched on the questions their label says they answer (see
indexer/labels.py), which keeps retrieval steady when a student rewords a question. On 101
rewordings of the course eval questions (eval/paraphrase_eval.json) this finds the right section
in the top 5 for 100 of them.

The index (written by indexer/output.py) is loaded as is: keyword postings are precomputed and
vectors are stored as float32, so a cold Cloudflare Worker doesn't spend its CPU allowance
tokenizing every section or parsing megabytes of JSON numbers.
"""
import array
import asyncio
import json
import math
import re
import sys
from collections import Counter, defaultdict
from operator import mul
from pathlib import Path

# A C-speed dot product (Python 3.12+), several times faster than sum(map(mul, ...)).
dot = getattr(math, "sumprod", None) or (lambda a, b: sum(map(mul, a, b)))

PC141_TOP_N = 5  # sections the model reads from the course documents
LAURIER_TOP_N = 3  # and from Laurier pages
LAURIER_POOL = 10  # Laurier sections the reranker scores
LAURIER_PER_PAGE = 2  # so one long page can't crowd out the others
LAURIER_MIN_RERANK = 0.01  # below this the reranker says the section is unrelated

# "Laurier" is on every university page, so in a question it only favours sections that happen to
# say it (a policy's "Purpose", the lab manual's parking-space example).
STOPWORDS = set(
    "a an and are as at be by can do does for from has have how i if in is it its me my of on or our so that the their them "
    "then there these this to was we what when where which who why will with you your laurier wlu wilfrid".split()
)

# Students' words -> the words the course documents and Laurier pages use. Added to the search
# query only; the model still sees the original question.
SYNONYMS = [
    (r"\b(chat ?gpt|copilot|gemini|claude|gen ?ai|generative|llms?|ai)\b", "AI-based systems, generative AI tools"),
    (r"\b(sick|ill|flu|covid|doctor)\b", "illness, medical documentation"),
    (r"\b(miss|missed|missing|skip|skipped|absent|absence)\b", "absence, attendance, make-up"),
    (r"\b(phones?|laptops?|tablets?|devices?|smart ?watch)\b", "digital devices"),
    (r"\b(cheat|cheating|copy|copied|copying)\b", "plagiarism, academic misconduct"),
    (r"\b(hand in|turn in|upload|submit|submission)\b", "submit, Dropbox, MyLearningSpace"),
    (r"\blate\b", "late submission deduction"),
    (r"\b(counts? as|considered|means?|meaning|defined?|definitions?)\b", "definitions, defined, includes"),
    (r"\b(marks?|marking|graded)\b", "grade, grading"),
    (r"\b(prof|professor|teacher|ta|contact)\b", "instructor, IA, email"),
]


def expand_query(question):
    extra = [words for pattern, words in SYNONYMS if re.search(pattern, question, re.I)]
    return f"{question} ({'; '.join(extra)})" if extra else question


def stem(word):
    """Light suffix stripping, so "missed"/"missing" match "miss" and "labs" matches "lab"."""
    if len(word) <= 3 or re.search(r"\d", word):
        return word
    s = word
    if s.endswith("ies") and len(s) > 4:
        s = s[:-3] + "y"
    elif s.endswith("sses"):
        s = s[:-2]
    elif re.search(r"(ch|sh|x|z)es$", s):
        s = s[:-2]
    elif s.endswith("ing") and len(s) > 5:
        s = s[:-3]
    elif s.endswith("ed") and len(s) > 4:
        s = s[:-2]
    elif s.endswith("s") and not re.search(r"(ss|us|is)$", s):
        s = s[:-1]
    if s != word and re.search(r"([bdgmnprt])\1$", s):
        s = s[:-1]  # "submitt" -> "submit"
    return s


def tokenize(text):
    return [stem(t) for t in re.findall(r"\w+", text.lower()) if t not in STOPWORDS]


def postings(texts):
    """The keyword index of some texts: {"lengths": [tokens per text], "postings": {word: [[text, count]]}}."""
    out = defaultdict(list)
    lengths = []
    for i, text in enumerate(texts):
        counts = Counter(tokenize(text))
        lengths.append(sum(counts.values()))
        for word, f in counts.items():
            out[word].append([i, f])
    return {"lengths": lengths, "postings": dict(out)}


class BM25:
    """Okapi BM25 keyword ranking over a fixed list of texts, from their precomputed postings."""

    def __init__(self, index, k1=1.5, b=0.75):
        self.k1 = k1
        self.postings = index["postings"]
        lengths = index["lengths"]
        self.n = len(lengths)
        avg = sum(lengths) / max(self.n, 1)
        self.norm = [k1 * (1 - b + b * length / avg) for length in lengths]

    @classmethod
    def of(cls, texts):
        return cls(postings(texts))

    def rank(self, query):
        """[(index, score)] best first, only texts that share a word with the query."""
        scores = defaultdict(float)
        for w in set(tokenize(query)):
            if posting := self.postings.get(w):
                df = len(posting)
                idf = math.log((self.n - df + 0.5) / (df + 0.5) + 1)
                for i, f in posting:
                    scores[i] += idf * f * (self.k1 + 1) / (f + self.norm[i])
        return sorted(scores.items(), key=lambda x: (-x[1], x[0]))


def rrf(rankings, k=60):
    """Reciprocal rank fusion of several rankings of (index, score); returns indices best first."""
    fused = Counter()
    for ranking in rankings:
        for rank, (i, _) in enumerate(ranking):
            fused[i] += 1 / (k + rank + 1)
    return [i for i, _ in fused.most_common()]


def by_similarity(query_vector, vectors):
    """[(index, score)] best first. Stored vectors are unit length, so a dot product ranks by cosine."""
    scores = [dot(query_vector, v) for v in vectors]
    return sorted(enumerate(scores), key=lambda x: -x[1])


def read_vectors(path, dim):
    """Rows of a little-endian float32 file, as lists of floats."""
    a = array.array("f")
    a.frombytes(Path(path).read_bytes())
    if sys.byteorder != "little":
        a.byteswap()
    flat = a.tolist()
    return [flat[i : i + dim] for i in range(0, len(flat), dim)]


class Corpus:
    """The index in index/ (see indexer/output.py), ready to search."""

    def __init__(self, index_dir):
        load = lambda name: json.loads((Path(index_dir) / name).read_text(encoding="utf-8"))
        self.manifest = load("manifest.json")
        self.chunks = load("sections.json")
        phrases = load("phrases.json")
        bm25 = load("bm25.json")
        vectors = read_vectors(Path(index_dir) / "vectors.bin", self.manifest["dim"])
        self.course = [i for i, c in enumerate(self.chunks) if c["kind"] == "pc141"]
        self.laurier = [i for i, c in enumerate(self.chunks) if c["kind"] == "laurier"]
        self.course_bm25 = BM25(bm25["pc141"])
        self.laurier_bm25 = BM25(bm25["laurier"])
        self.course_vectors = [vectors[i] for i in self.course]
        self.laurier_vectors = [vectors[i] for i in self.laurier]
        # A section's label questions, matched on their own: its best-matching question counts.
        # Phrase vectors follow the section vectors in vectors.bin.
        position = {chunk: n for n, chunk in enumerate(self.course)}
        self.questions = [(position[i], vectors[len(self.chunks) + k]) for k, (i, _) in enumerate(phrases)]
        self.by_section = {(c.get("file"), c["section"]): c for c in self.chunks if c["kind"] == "pc141"}

    def question_ranking(self, query_vector):
        best = {}
        for n, v in self.questions:
            best[n] = max(best.get(n, -1.0), dot(query_vector, v))
        return sorted(best.items(), key=lambda x: -x[1])

    async def search_course(self, query, query_vector, models):
        """The best PC141 sections: every section is reranked (there are few), then the reranker's
        order is fused with the keyword, vector and label-question rankings."""
        rankings = [self.course_bm25.rank(query), by_similarity(query_vector, self.course_vectors), self.question_ranking(query_vector)]
        pool = rrf(rankings)
        scores = await models.rerank(query, [self.chunks[self.course[n]]["search_text"] for n in pool])
        reranked = sorted(zip(pool, scores), key=lambda x: -x[1])
        score_of = dict(reranked)
        best = rrf([reranked, *rankings])[:PC141_TOP_N]
        return [{**self.chunks[self.course[n]], "score": score_of[n]} for n in best]

    async def search_laurier(self, query, query_vector, models):
        """The best Laurier sections: keyword and vector rankings fused, at most two per page,
        then the reranker picks the few it judges related."""
        fused = rrf([self.laurier_bm25.rank(query)[:50], by_similarity(query_vector, self.laurier_vectors)[:50]])
        pool, per_page = [], Counter()
        for n in fused:
            page = self.chunks[self.laurier[n]]["id"].split("#")[0]
            if per_page[page] < LAURIER_PER_PAGE:
                per_page[page] += 1
                pool.append(n)
            if len(pool) == LAURIER_POOL:
                break
        texts = [self.chunks[self.laurier[n]]["search_text"] for n in pool]
        reranked = sorted(zip(pool, await models.rerank(query, texts)), key=lambda x: -x[1])
        return [{**self.chunks[self.laurier[n]], "score": s} for n, s in reranked if s >= LAURIER_MIN_RERANK][:LAURIER_TOP_N]

    async def search(self, question, models):
        """Numbered sources for the prompt: PC141 sections first, then Laurier sections."""
        query = expand_query(question)
        [query_vector] = await models.embed([query])
        course, laurier = await asyncio.gather(self.search_course(query, query_vector, models), self.search_laurier(query, query_vector, models))
        return [{"n": n, **s} for n, s in enumerate(self.with_intros(course) + laurier, start=1)]

    def with_intros(self, found):
        """An announcement's opening text ("Labs are held on alternate weeks in Room N2089") is
        context for every subsection under it, so the best-ranked subsection carries it as `intro`."""
        seen = {c["id"] for c in found}
        out = []
        for c in found:
            top, *rest = c["section"].split(" > ")
            parent = rest and self.by_section.get((c["file"], top))
            if parent and parent["id"] not in seen:
                seen.add(parent["id"])
                c = {**c, "intro": parent["text"]}
            out.append(c)
        return out
