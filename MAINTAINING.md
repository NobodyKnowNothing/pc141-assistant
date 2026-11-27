# Maintaining the PC141 Assistant

Everything needed to keep the assistant running. If something here is wrong or missing, fix this page.

- **Site:** <https://pc141-assistant.vercel.app>
- **Status:** <https://pc141-assistant.vercel.app/status.html>. Check this first, whenever anything seems off.
- **API:** <https://wlu-rag-api.nobodyknownothing.workers.dev> (a Cloudflare Worker)
- **Code:** <https://github.com/NobodyKnowNothing/pc141-assistant>, branch `vercel-deploy` (the site and the API both deploy from it)

## Routine tasks

### Add, replace or remove a course PDF

On GitHub, open `files/` (the repo opens on `vercel-deploy`, the branch the site deploys from), then:

- **To add a PDF:** *Add file > Upload files*, drop the PDF in, then *Commit changes*.
- **To replace one:** upload the new version with exactly the same file name.
- **To remove one:** open the PDF, then use *⋯ > Delete file* and *Commit changes*.

The change is live within about five minutes. Check that `/status` lists the document with a new build time.

- **File names are citation names.** Students see the name without `.pdf`, so call a file what students should see: `PC141 Lab Syllabus (Winter 2027).pdf`. Don't use `< > : " / \ | ? *`, because Windows can't use those characters.
- **Use real text, not scans.** A scanned PDF has no text to search. It's skipped and `/status` says so. Export the document from Word, Google Docs or MyLS instead.
- **Several files at once:** upload them in one commit. Separate commits also work, but each one starts its own build.
- **If it didn't work:** `/status` shows a red line with the reason, and GitHub shows a red ✗ next to the commit (click it for the build log). Students keep getting the previous version until a build succeeds. Fix the cause (usually the file) and upload again. A build that failed because the daily model allowance ran out is retried automatically the next morning.

### Each August: the new Academic Calendar

The Calendar links in `config.py` are for one academic year: `y=93` is 2026/27. `/status` warns once that year has ended. On GitHub, edit `config.py` (pencil icon) as follows:

1. On <https://academic-calendar.wlu.ca>, open the new year's version of each Calendar page listed in `LAURIER_PAGES`, and copy its address into the `url` (the `y=` number changes). The term-dates pages also change their `t=` number, so update their titles too, for example "Fall Term 2027".
2. Set `CALENDAR_YEAR` and `CALENDAR_ENDS`.
3. Commit. A URL change makes the next build fetch those pages again.

### Read the answers students marked wrong

On a computer with the repo set up (see *Working on a computer* below), run:

```
python admin.py reports          # the last 30 days (--all for everything)
python admin.py delete-report 12 # once you've dealt with one
```

Each report has the question, the answer as the student saw it with its citations, the student's note, and when the index it came from was built. The usual fixes are:
- **A document is wrong or missing:** correct or upload the PDF.
- **A Laurier page is missing:** add it to `LAURIER_PAGES` in `config.py`.
- **A retrieval or wording problem:** add the question to `eval/web_eval.json` and look at `rag/`.

Only reported questions are kept. Other questions aren't logged anywhere.

## How it works

```
files/*.pdf ──┐                           ┌─► Cloudflare Worker (cloudflare/worker.py) ◄── the site (frontend/, on Vercel)
              ├─► indexer ─► index/ ──────┤      answers with rag/ + Workers AI
config.py  ───┘   (python -m indexer)     └─► app.py (the same API on an ordinary server)
(Laurier pages)
```

- **`indexer/`** turns the PDFs and Laurier pages into `index/`: sections, labels, vectors and a keyword index. It reuses everything that hasn't changed, so a typical build only labels and embeds one new PDF's sections.
- **`rag/`** answers a question from `index/`. It finds the best sections, has the model write cited claims, and checks every quote against its source. It uses only the standard library.
- **`api/`** is the HTTP API, shared by the Worker and `app.py`: `POST /api/ask`, `POST /api/report` and `GET /api/status`.
- **`models/`** holds the three model calls (embed, rerank, generate): Workers AI now (`cloudflare.py`), local models later (`local.py`).
- **`storage/`** is what persists between builds and requests. On Cloudflare that's Workers KV and D1; locally it's `state/`.
  - **KV `labels`:** each section's label, saved as they're made.
  - **KV `index`:** the last deployed index. It seeds the next build and is the backup.
  - **KV `build`:** the last build's result, shown on `/status`.
  - **D1 `usage`:** today's question counts per visitor, stored as a hash of the IP address. Old rows are deleted daily.
  - **D1 `reports`:** answers marked wrong.
- **`config.py`** holds every setting: the models, limits, Laurier pages, term dates and Cloudflare ids.
- **`cloudflare/`** and **`vercel.json`** are the throwaway hosting wrappers. Nothing else knows about Cloudflare or Vercel, apart from `models/cloudflare.py` and `storage/cloudflare.py`, which `config.py` chooses.

### The automatic parts

- **Every push to `vercel-deploy`:**
  - Vercel republishes `frontend/`.
  - Workers Builds runs `cloudflare/build.py`, then `cloudflare/deploy.py`:
    1. If a newer commit is already waiting, it skips, because that commit's own build includes this one.
    2. It builds and checks `index/`. Any error stops here, the live version stays, and the error goes to `/status`.
    3. It deploys the Worker, then saves the index and the result to KV.
- **Daily at 08:00 UTC (3–4 am in Waterloo),** the Worker's cron does two things:
  - It deletes yesterday's question counts.
  - It starts a build through the deploy hook, but only if one is needed: the last build failed, the Laurier pages predate the current term (terms start Jan 1, May 1 and Sep 1), or sections are still waiting for labels.

### Limits (free plans)

- **Workers AI:** 10,000 neurons a day, shared by students and builds, resetting at 00:00 UTC (7 or 8 pm in Waterloo). That's roughly 250 questions a day.
  - When it runs out, the site says "try again after …".
  - A label costs about 10–15 neurons. At most `MAX_LABELS_PER_BUILD` (120) sections are labelled per build; the rest stay searchable and are labelled in later builds.
- **Per visitor:** 10 questions per UTC day (`QUESTIONS_PER_IP_PER_DAY`) and 20 reports.
- **Worker CPU:**
  - The free plan nominally allows 10 ms per request, with some tolerance for occasional overruns.
  - A Python Worker uses about 80 ms on a cold start and 40–100 ms on a warm one (measured Nov 2026; before the index was optimized it was about 1 s and 100 ms).
  - If requests ever start failing with error 1102 ("exceeded resource limits"), the choices are the Workers Paid plan ($5 a month) or moving to the local server.
- **Workers Builds:** 3,000 build minutes a month, and a build takes about 2–3 minutes.
- **KV:** 1,000 writes a day. A build writes a few, and labelling writes one per 8 labels.
- **D1:** 100,000 rows written a day.

## Working on a computer

You need Python 3.12+ and Node 22+ (for `npx wrangler`).

```
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt      # Windows; .venv/bin/pip elsewhere
npx wrangler login                                      # Cloudflare access for the models and KV
.venv\Scripts\python -m pytest tests                    # tests: no network, no model calls
.venv\Scripts\python app.py                             # the whole assistant at http://localhost:8000
```

`app.py` uses the real Cloudflare models, so questions cost from the shared allowance. Its own question counts and reports go in `state/app.db`, not D1. Questions from your own machine aren't limited.

**Other commands:**
- `python -m indexer`: build `index/` here. Add `--refresh-laurier` to re-fetch every Laurier page now, or `--from-scratch` to ignore the previous index (labels are still reused).
- `python eval/evaluate.py retrieval|rewordings|answers`: measure quality against `app.py` (start `app.py` first). Each mode fits in a day's allowance, but all three together don't.
- `python cloudflare/build.py && python cloudflare/deploy.py`: deploy from your machine, exactly as Workers Builds does. Use it if Builds is unavailable.
- `python admin.py build-status`: show the last build's result.

Tests use a small fixture corpus (`tests/conftest.py`), so changing the PDFs never breaks them.

## Settings outside the repo

These live in dashboards, so they're listed here.

**Cloudflare** (dash.cloudflare.com, account `33f8b40a94124ce827f385f493ec5276`):
- **Worker `wlu-rag-api` > Settings > Build:**
  - Git repository: `NobodyKnowNothing/pc141-assistant`, production branch `vercel-deploy`.
  - Build command: `pip install -r requirements.txt && python cloudflare/build.py`
  - Deploy command: `python cloudflare/deploy.py`
  - Build watch paths, exclude: `*.md`, `eval/*`, `tests/*` (documentation and tests don't need a build).
  - API token (under *Advanced settings*): the one Cloudflare creates automatically. It deploys the Worker.
  - Python: `.python-version` says 3.14, the version the build image already has (another version is installed on every build, which takes about 4 minutes).
  - Build variables: `PC141_API_TOKEN` (encrypted). It's the API token "pc141 builds", with *Workers AI: Edit*, *Workers KV Storage: Edit*, *Workers Scripts: Edit* and *D1: Edit*, which the indexer uses for labels, embeddings and KV. Add `REFRESH_LAURIER` = `1` and retry the latest build to re-fetch every Laurier page now; then remove it.
  - Deploy Hooks: one hook for branch `vercel-deploy`. Its URL is the Worker secret below.
- **Worker `wlu-rag-api` > Settings > Variables and Secrets:** `DEPLOY_HOOK_URL` (a secret), the deploy hook's URL, which the daily cron calls.
- **Storage:** KV namespace `pc141-state`, D1 database `pc141-app`. Their ids are in `config.py` and `cloudflare/wrangler.jsonc`, and the tables are in `storage/schema.sql`.
- **Ignore:** the D1 database `wlu-policies` belongs to the older design on `main` and isn't used.

**Vercel** (project `pc141-assistant`): the production branch is `vercel-deploy`, and `vercel.json` publishes `frontend/` as a static site.

**GitHub:** the repository's default branch is `vercel-deploy` (*Settings > General > Default branch*), so the upload page starts on the branch the site deploys from. `main` holds the older design. Its weekly "Update policy index" workflow no longer runs, because GitHub runs scheduled workflows only on the default branch.

## Moving to a local server

The website, the API, the indexer and the PDF workflow stay the same. Only the hosting changes.

1. On the server, clone the repo and run `pip install -r requirements-dev.txt -r requirements-local.txt`. Install [Ollama](https://ollama.com) and `ollama pull gemma4:26b` (the name is in `config.LOCAL_MODELS`).
2. While Cloudflare is still running, run `python admin.py copy-state`. This copies the labels, the last index and the reports into `state/`.
3. In `config.py`, set `MODELS = "local"` and `STATE = "local"`.
4. Run `python -m indexer` once. It re-embeds everything with the local embedding model and keeps the labels (they're redone only if the label model's name changed).
5. Run `uvicorn app:app --host 0.0.0.0 --port 8000` as a service behind the university's HTTPS proxy. Set the proxy to send `X-Forwarded-For`, so the per-visitor limit sees students' addresses.
6. Keep the GitHub upload workflow by having the server run `git pull` every few minutes. `app.py` notices changed PDFs within 5 minutes and rebuilds. Alternatively, make `files/` a shared folder.
7. Run `python eval/evaluate.py answers` and compare it with `eval/results/answers.json` from the Cloudflare version. Then point the course link at the server.
8. Delete `cloudflare/`, `vercel.json` and `frontend/config.js` (`app.py` serves its own), and disconnect Workers Builds and Vercel.

`models/local.py` hasn't been run against Ollama yet. Step 7 is where you'd find out if it needs work.
