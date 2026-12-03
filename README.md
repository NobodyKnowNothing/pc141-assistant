# PC141 Course Assistant

A question-answering assistant for students in **PC141 at Wilfrid Laurier University**. It answers the questions students email about: "When is my lab?", "What do I do if I miss it?", "Where do I submit my post-lab?", "What is the penalty for a first plagiarism offence?". Every statement in an answer cites the section it came from, and its quote is checked against that section.

- **Site:** <https://pc141-assistant.vercel.app>. The [status page](https://pc141-assistant.vercel.app/status.html) shows what it answers from and whether the last update worked.
- **Maintaining it:** [MAINTAINING.md](MAINTAINING.md) covers adding PDFs, how the Calendar moves to each new edition, reading reported answers, the settings and limits, moving to someone else's accounts, and moving to a local server.
- **Handing it over:** [HANDOVER.md](HANDOVER.md) walks a new owner through taking over the accounts, without needing to be technical.
- **AI assistants** (Copilot, ChatGPT and others): [AGENTS.md](AGENTS.md) tells them how to work on this repository.

## Updating the course PDFs

The assistant answers from the PDFs in the [`files/`](files/) folder. Change them on the GitHub website; there's nothing else to do. You need a GitHub account that the repository's owner has added as a collaborator.

**Add a PDF, or replace one with a new version**
1. Sign in to GitHub, then open the [upload page for `files/`](https://github.com/NobodyKnowNothing/pc141-assistant/upload/vercel-deploy/files).
2. Drag the PDF onto the page. To replace a document, use exactly the same file name as the old one.
3. Click **Commit changes** at the bottom of the page.

**Remove a PDF**
1. Open the [`files/` folder](https://github.com/NobodyKnowNothing/pc141-assistant/tree/vercel-deploy/files) and click the PDF.
2. Click **⋯** at the top right of the file, then **Delete file**.
3. Click **Commit changes**, then **Commit changes** again in the box that opens.

**Check it worked.** After about 5 minutes, open the [status page](https://pc141-assistant.vercel.app/status.html). It should show a new *Built* time and list the document. If something went wrong, it shows a warning that says why.

**Before you upload:**
- **The file name is what students see** in citations, without `.pdf`. For example, `PC141 Lab Syllabus (Winter 2027).pdf`.
- **Use a PDF with real text, not a scan.** Export it from Word, Google Docs or MyLS. A scanned PDF is skipped.
- **Upload several files at once** if you're changing more than one, so they go in one update.

## Layout

| Path | What it is |
|---|---|
| [`files/`](files/) | The course PDFs. Every PDF here is used, cited by its file name. Upload, replace or delete them on GitHub; the rest is automatic. |
| [`config.py`](config.py) | All settings: models, limits, the Laurier pages, term dates, Cloudflare ids. |
| [`rag/`](rag/) | Answering: retrieval, the prompt, checking the model's claims (standard library only). |
| [`indexer/`](indexer/) | Builds `index/` from `files/` and the Laurier pages (`python -m indexer`), reusing what hasn't changed. |
| [`api/`](api/) | The HTTP API, shared by the Worker and `app.py`, and the GitHub issue for each report. |
| [`models/`](models/), [`storage/`](storage/) | Model calls and persistent state: a Cloudflare and a local version of each. |
| [`app.py`](app.py) | The site and API as an ordinary server (`python app.py`). |
| [`admin.py`](admin.py) | Maintenance commands: reported answers, the last build, copying state to a local server. |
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

1. **Sources.** About 600 sections: 64 from the course PDFs and the rest from 34 official Laurier pages (Academic Calendar rules and dates, student pages on academic integrity, Gen AI, deferred exams, absences and Accessible Learning, and the university policies a student is likely to need). Each section keeps its citation; Laurier citations link to the exact place on the page.
2. **Retrieval.** Questions are embedded with `bge-small-en-v1.5` and scored by the `bge-reranker-base` cross-encoder.
   - **PC141:** every section is ranked by BM25, by embedding similarity, by its label's questions, and by the reranker; the four rankings are fused and the top 5 kept. A label (what the section is about and the questions it answers, written once by Gemma 4) is why "marking scheme?" finds the lab manual's bare weight table.
   - **Laurier:** BM25 and embedding rankings are fused, the top 10 (at most 2 per page) are reranked, and up to 3 the reranker judges related are kept.
3. **Answer.** The model may use only the numbered sources. It returns claims as JSON, each with source numbers and an exact quote. A claim is filed under PC141 or Laurier by the source it cites, so a university policy is never shown as a course rule.
4. **Checks** (`rag/verify.py`):
   - A claim citing no source is dropped.
   - A claim is marked unverified if its quote isn't in the cited section, if it states a number, time or email the section doesn't contain, or if it cites both a PC141 and a Laurier source.
   - The status is `answered` if every claim passed, `partial` if any didn't, and `not_found` ("couldn't find an answer") if no claim is left.

The page has a **This answer is wrong** button. Reported answers are the only questions kept: each opens a GitHub issue labelled `report`, and all are in the database (`python admin.py reports`).

## API

- `POST /api/ask` with `{"question": "What do I do if I miss my lab?"}` returns `{status, pc141: [claims], laurier: [claims], unverified, sources}`. Add `"retrieveOnly": true` for the sources only.
  - Each IP address gets 10 questions per UTC day. After that, or when the daily model allowance is used up, the response is `429` with the reset time.
- `POST /api/report` with `{"question", "answer", "comment"}` (`answer` is the object `/api/ask` returned) saves a wrong answer (20 per IP per day). It also opens a GitHub issue labelled `report`, when a token is set and the repository is private: see [MAINTAINING.md](MAINTAINING.md#read-the-answers-students-marked-wrong).
- `GET /api/status` returns the indexed documents and Laurier pages, the last build, the number of reports and any warnings.

The Worker accepts browser requests only from the site and `http://localhost:8000`.

## Quick start

See [MAINTAINING.md › Working on a computer](MAINTAINING.md#working-on-a-computer) for details. On Windows:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest tests     # no network or Cloudflare access needed
npx wrangler login                       # app.py uses the Cloudflare models and KV
.venv\Scripts\python app.py              # http://localhost:8000
```

## Evaluation

With `app.py` running, run `python eval/evaluate.py retrieval`, `rewordings` or `answers`. Results are saved in [`eval/results/`](eval/results/).

- [`eval/web_eval.json`](eval/web_eval.json): 47 questions. 22 on the course documents (3 of them on the marking scheme), 4 common student emails, 10 on Laurier's student pages and Calendar, 6 on other policies, and 5 the sources can't answer.
- [`eval/paraphrase_eval.json`](eval/paraphrase_eval.json): 101 rewordings of 25 course questions.
- **Latest (Cloudflare, Nov 2026):** the right PC141 section retrieved for 25/26 questions and the right Laurier page for 17/17; the target section in the top 5 for 100/101 rewordings; all 42 answerable questions answered, and all 5 unanswerable ones flagged as not verifiable; 148/149 quotes verified; a median of 6 s per answer.
