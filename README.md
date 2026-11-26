# PC141 Course Assistant

A question-answering assistant for students in **PC141 at Wilfrid Laurier University**. It answers the questions students email about: "When is my lab?", "What do I do if I miss it?", "Where do I submit my post-lab?", "What is the penalty for a first plagiarism offence?". Every statement in an answer cites the section it came from, and its quote is checked against that section.

- **Site:** <https://pc141-assistant.vercel.app>. The [status page](https://pc141-assistant.vercel.app/status.html) shows what it answers from and whether the last update worked.
- **Maintaining it:** see [MAINTAINING.md](MAINTAINING.md). It covers adding PDFs, the yearly Calendar update, reading reported answers, every setting, and moving to a local server.

## Layout

| Path | What it is |
|---|---|
| [`files/`](files/) | The course PDFs. Every PDF here is used, cited by its file name. Upload, replace or delete them on GitHub; the rest is automatic. |
| [`config.py`](config.py) | All settings: models, limits, the Laurier pages, term dates, Cloudflare ids. |
| [`rag/`](rag/) | Answering: retrieval, the prompt, checking the model's claims (standard library only). |
| [`indexer/`](indexer/) | `files/` + Laurier pages → `index/` (`python -m indexer`), incremental. |
| [`api/`](api/) | The HTTP API, shared by the Worker and `app.py`. |
| [`models/`](models/), [`storage/`](storage/) | Model calls and persistent state, for Cloudflare now and a local server later. |
| [`app.py`](app.py) | The site and API as an ordinary server (`python app.py`). |
| [`frontend/`](frontend/) | The site: `index.html` and `status.html`. |
| [`cloudflare/`](cloudflare/), [`vercel.json`](vercel.json) | Throwaway hosting wrappers: the Worker, its build and deploy scripts. |
| [`tests/`](tests/) | `pytest tests`: a fixture corpus with fake models, so document changes never break tests. |
| [`eval/`](eval/) | Quality measurement: question sets and the latest results. |

`index/` and `state/` are built, not committed.

## How an answer is produced

```
question ─► rag/retrieval.py ──────────────────────► rag/prompt.py ─► answer model ─► rag/verify.py ─► answer
            5 PC141 sections + up to 3 Laurier        numbered          Gemma 4 26B     quotes,          claims marked
            sections (BM25 + embeddings + reranker)    sources           (JSON reply)    numbers, emails  verified or not
```

1. **Sources.** About 600 sections: the course PDFs, and 34 official Laurier pages (Academic Calendar rules and dates, student pages on academic integrity, Gen AI, deferred exams, absences and Accessible Learning, and the university policies a student is likely to need). Each section keeps its citation, with a link that scrolls to it for Laurier pages.
2. **Retrieval.** PC141 and Laurier sections are each ranked by BM25 keyword search, embedding similarity (`bge-small-en-v1.5`) and a cross-encoder reranker (`bge-reranker-base`), and the rankings are fused. PC141 sections also carry a label (what the section is about and the questions it answers, written once by Gemma 4), so "marking scheme?" finds the lab manual's bare weight table.
3. **Answer.** The model may use only the numbered sources. It returns JSON claims from PC141 documents and from Laurier pages in separate lists, each with source numbers and an exact quote. A university policy is never presented as a course rule.
4. **Checks.**
   - A claim citing no source is dropped.
   - A claim whose quote isn't in the cited section, or that states a number, time or email the section doesn't contain, is marked unverified.
   - If nothing is supported, the answer is "couldn't find an answer".

The page has a **This answer is wrong** button. Reported answers are the only questions kept (`python admin.py reports`).

## API

- `POST /api/ask` with `{"question": "What do I do if I miss my lab?"}` returns `{status, pc141: [claims], laurier: [claims], unverified, sources}`. Add `"retrieveOnly": true` for the sources only.
  - Each IP address gets 10 questions per UTC day. After that, and when the daily model allowance is used up, the response is `429` with the reset time.
- `POST /api/report` with `{"question", "answer", "comment"}` saves a wrong answer.
- `GET /api/status` returns the indexed documents and Laurier pages, the last build and any warnings.

## Quick start

```
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt
npx wrangler login
.venv/Scripts/python -m pytest tests
.venv/Scripts/python app.py          # http://localhost:8000
```

## Evaluation

With `app.py` running, use `python eval/evaluate.py retrieval|rewordings|answers`.

- [`eval/web_eval.json`](eval/web_eval.json) has 47 questions: course documents, admin, the marking scheme, key student pages, other policies, and 5 the sources can't answer.
- [`eval/paraphrase_eval.json`](eval/paraphrase_eval.json) has 101 rewordings of the course questions.
- Results are in [`eval/results/`](eval/results/).
