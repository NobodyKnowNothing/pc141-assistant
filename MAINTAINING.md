# Maintaining the PC141 Assistant

Everything needed to keep the assistant running. If something here is wrong or missing, fix this page.

- **Site:** <https://pc141-assistant.vercel.app>
- **Status page:** <https://pc141-assistant.vercel.app/status.html>. Check this first whenever anything seems off.
- **API:** <https://wlu-rag-api.nobodyknownothing.workers.dev> (a Cloudflare Worker)
- **Code:** <https://github.com/NobodyKnowNothing/pc141-assistant>, branch `vercel-deploy` (the site and the API both deploy from it)

## Routine tasks

### Add, replace or remove a course PDF

Follow the steps in [README.md › Updating the course PDFs](README.md#updating-the-course-pdfs). You need to be a collaborator on the repository, because it's private. Uploads commit to `vercel-deploy`, the branch the site deploys from, and the change is live within about five minutes.

- **File names are citation names.** Students see the name without `.pdf`. Don't use `< > : " / \ | ? *`, because Windows can't use those characters.
- **Use real text, not scans.** A scanned PDF has no text to search. It's skipped and the status page says so.
- **Only PDFs are used.** Other files in `files/` are ignored, with a warning on the status page.
- **Several files at once:** upload them in one commit. Separate commits also work, but each one starts its own build.
- **If it didn't work:** the status page shows a warning with the reason, and GitHub shows a red ✗ next to the commit (click it for the build log). Students keep getting the previous version until a build succeeds. Fix the cause (usually the file) and upload again. A build that failed because the daily model allowance ran out is retried automatically the next morning.

### The new Academic Calendar each September (automatic)

Each edition of the Calendar gives every page new links, so `config.py` doesn't hold Calendar links. It names each Calendar page by the titles of the links that lead to it from the edition's front page, for example `["University Undergraduate Regulations", "Examinations"]`. In a title, `{start}` and `{end}` are the edition's years, so `"Fall Term {start} - 12-week courses"` is "Fall Term 2026 - 12-week courses" in 2026/2027.

The build looks the links up once a term, and again when the edition has ended, when a page's titles in `config.py` change, or with `--refresh-laurier` (`indexer/calendar.py`):
1. It reads the list of editions on <https://academic-calendar.wlu.ca> and uses the latest that has started. Editions run September 1 to August 31, so a new one published in the spring isn't used before September.
2. It follows the titles from that edition's front page. A link must stay in the same edition: Laurier's site sends an id from another edition to a different Calendar instead of failing.

The edition's years come from there too: citations show them in the publisher ("Undergraduate Academic Calendar 2026/27"). Nothing needs editing each year, but the status page warns when something needs a look:
- **"The 2026/27 Academic Calendar ended on 2027-08-31, and its next edition wasn't found"**: the new edition isn't on the home page yet. The previous one is still used, and the daily build looks again each day. If the new edition is out but still not found, Laurier has changed the home page's link text ("2027/2028 Undergraduate Calendar"); fix `EDITION` in `indexer/calendar.py`.
- **"Laurier page exams couldn't be refreshed (no links titled "Examinations" …)"**: Laurier renamed a link, and the previous copy is still used. Open the edition on the Calendar site, find the page, and copy the new link titles into its `calendar` list in `config.py`. Keep its `id`.
- **"The Academic Calendar's pages couldn't be looked up (…)"**: the Calendar site couldn't be read at all (down, or its home page changed). The Calendar pages use the links found last time, and the next build tries again.

### Read the answers students marked wrong

Each report opens a GitHub issue labelled `report` (see *Report issues* under *Settings outside the repo*). On GitHub, open **Issues** and filter by the `report` label. Watching the repository (*Watch > Custom > Issues*) sends an email for each one. An issue holds the question, the student's note, the answer they saw with its citations, and when the index it came from was built. Fix the cause, then close the issue. The usual fixes are:
- **A document is wrong or missing:** correct or upload the PDF.
- **A Laurier page is missing:** add it to `LAURIER_PAGES` in `config.py`. A Calendar page takes a `calendar` list of link titles instead of a `url` (see above).
- **A retrieval or wording problem:** add the question to `eval/web_eval.json` and look at `rag/`.

At most 20 issues are opened a day (`REPORT_ISSUES_PER_DAY`). Every report is also kept in the database, including any that didn't get an issue (over the cap, GitHub unreachable, or the repository public). To read them there, on a computer with the repo set up (see *Working on a computer* below):

```
python admin.py reports          # the last 30 days (--all for everything)
python admin.py delete-report 12 # removes one from the database
```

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
- **`api/`** is the HTTP API, shared by the Worker and `app.py`: `POST /api/ask`, `POST /api/report` and `GET /api/status`. `api/github.py` opens an issue for each report.
- **`models/`** holds the three model calls (embed, rerank, generate): Workers AI now (`cloudflare.py`), local models later (`local.py`).
- **`storage/`** is what persists between builds and requests. On Cloudflare that's Workers KV and D1; locally it's `state/`.
  - **KV `labels`:** each section's label, saved as they're made.
  - **KV `index`:** the last deployed index. It seeds the next build and is the backup.
  - **KV `build`:** the last build's result, shown on the status page.
  - **D1 `usage`:** today's question and report counts per visitor, keyed by a hash of the IP address and the day, and today's count of report issues. Old rows are deleted daily.
  - **D1 `reports`:** answers marked wrong.
- **`config.py`** holds every setting: the models, limits, Laurier pages, term dates and Cloudflare ids.
- **`cloudflare/`**, **`vercel.json`** and **`frontend/config.js`** are the throwaway hosting wrappers. The only other Cloudflare code is `models/cloudflare.py` and `storage/cloudflare.py`, which `config.MODELS` and `config.STATE` select.

### The automatic parts

- **Every push to `vercel-deploy`:**
  - Vercel republishes `frontend/`.
  - Workers Builds runs `cloudflare/build.py`, then `cloudflare/deploy.py`:
    1. If a newer commit is already waiting, it skips, because that commit's own build includes this one.
    2. It builds and checks `index/`. Any error stops here, the live version stays, and the error goes to the status page.
    3. It deploys the Worker, then saves the index and the result to KV. A failed deploy is also recorded for the status page.
- **Daily at 08:00 UTC (3–4 am in Waterloo),** the Worker's cron does two things:
  - It deletes yesterday's per-visitor counts.
  - It starts a build through the deploy hook, but only if one is needed: the last build failed, a Laurier page is missing or predates the current term (terms start Jan 1, May 1 and Sep 1), the Academic Calendar has ended (to look for the next edition), or sections are still waiting for labels.

### Limits

These are the free plans' limits. On **Workers Paid** ($5 USD a month), Cloudflare bills Workers AI use past 10,000 neurons a day at $0.011 per 1,000 neurons (under a tenth of a cent a question) instead of refusing it. Paid also allows a Worker 30 s of CPU instead of 10 ms, and raises the KV, D1 and build limits.

- **Workers AI:** 10,000 neurons a day, shared by students and builds, resetting at 00:00 UTC (7 or 8 pm in Waterloo). That's roughly 250 questions a day.
  - When it runs out, the site says "try again after …".
  - A label costs about 10–15 neurons. At most `MAX_LABELS_PER_BUILD` (120) sections are labelled per build; the rest stay searchable and are labelled in later builds.
- **Per visitor:** 10 questions per UTC day (`QUESTIONS_PER_IP_PER_DAY`) and 20 reports. Report issues: 20 a day from everyone together (`REPORT_ISSUES_PER_DAY`).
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

With the default settings, `app.py` uses the real Cloudflare models (questions cost from the shared allowance) and the shared labels in KV. Its own question counts, reports and build results go in `state/`, not D1 or KV. Questions from your own machine aren't limited. It opens report issues only if the `REPORTS_GITHUB_TOKEN` environment variable is set.

**Other commands** (with the venv active: `.venv\Scripts\activate`, or `source .venv/bin/activate` elsewhere):
- `python -m indexer`: build `index/` here (new labels are saved to KV and cost from the allowance). Add `--refresh-laurier` to re-fetch every Laurier page now, or `--from-scratch` to ignore the previous index (labels are still reused).
- `python eval/evaluate.py retrieval|rewordings|answers`: measure quality against `app.py` (start `app.py` first). Each mode fits in a day's allowance, but all three together don't.
- `python cloudflare/build.py`, then `python cloudflare/deploy.py`: deploy from your machine, exactly as Workers Builds does. Use it if Builds is unavailable.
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
  - Python: `.python-version` says 3.14, the build image's own version. Any other version would be installed on every build, adding about 4 minutes.
  - Build variables: `PC141_API_TOKEN` (encrypted). It's the API token "pc141 builds", with *Workers AI: Edit*, *Workers KV Storage: Edit*, *Workers Scripts: Edit* and *D1: Edit*, which the indexer uses for labels, embeddings and KV. Add `REFRESH_LAURIER` = `1` and retry the latest build to re-fetch every Laurier page now; then remove it.
  - Deploy Hooks: one hook for branch `vercel-deploy`. Its URL is the Worker secret below.
- **Worker `wlu-rag-api` > Settings > Variables and Secrets:**
  - `DEPLOY_HOOK_URL` (a secret): the deploy hook's URL, which the daily cron calls.
  - `REPORTS_GITHUB_TOKEN` (a secret): the token that opens report issues. See *Report issues* below.
- **Storage:** KV namespace `pc141-state`, D1 database `pc141-app`. Their ids are in `config.py` and `cloudflare/wrangler.jsonc`, and the tables are in `storage/schema.sql`.
- **Ignore:** the D1 database `wlu-policies` belongs to the older design on `main` and isn't used.

**Vercel** (project `pc141-assistant`): the production branch is `vercel-deploy`, and `vercel.json` publishes `frontend/` as a static site.

**GitHub:** the repository's default branch is `vercel-deploy` (*Settings > General > Default branch*), so the upload page starts on the branch the site deploys from. `main` holds the older design. Its weekly "Update policy index" workflow no longer runs, because GitHub runs scheduled workflows only on the default branch.

**The repository is private.** Anyone who uploads PDFs or handles reports must be added under *Settings > Collaborators*. Keep it private: a report can hold a student's own words, so the Worker opens report issues only while the repository is private. If it's made public, reports stay in the database only.

**Report issues** are opened with a fine-grained token, stored as the Worker secret `REPORTS_GITHUB_TOKEN`. The issues appear under the name of the token's owner. If issues stop appearing, the Worker's logs (*Worker > Observability*, search for `GitHub issue`) have a line `Report N: GitHub issue …` with the reason. The usual reason is an expired token. To replace it:
1. Create a fine-grained token: *your profile > Settings > Developer settings > Personal access tokens > Fine-grained tokens*. Give it access to only this repository, with *Issues: Read and write*; *Metadata: Read* is added automatically. Note its expiry date.
2. In Cloudflare, edit the secret `REPORTS_GITHUB_TOKEN` (*Worker `wlu-rag-api` > Settings > Variables and Secrets*) and paste the new token. No build is needed.
3. Send a report from the site and check that an issue appears.

## Moving to someone else's accounts

How the assistant moves to a new owner's GitHub, Cloudflare and Vercel accounts. [HANDOVER.md](HANDOVER.md) is the owner's side of the same steps. Do it in one sitting with the owner, because they approve the GitHub connections and enter their own card and tokens. Students keep using the old site until step 7, when it is down for a few minutes.

0. **Keep the old reports.** Run `python admin.py reports --all` while `config.py` still points at your account. Reports that opened GitHub issues move with the repository anyway.
1. **GitHub.** Go to *Settings > General > Danger Zone > Transfer ownership* and enter the owner's username. They must accept from GitHub's email within a day.
   - You stay on as a collaborator.
   - Old links redirect, unless someone creates a repository with the same name under your account.
   - Your Workers Builds and Vercel may stop building. That's fine.
2. **Cloudflare access.** The owner invites you as *Super Administrator* (*Manage account > Members*). They subscribe to Workers Paid (*Workers & Pages > Plans*) with their own card. Open *Workers & Pages* in their account once and choose its workers.dev subdomain. The API will then be at `https://wlu-rag-api.<subdomain>.workers.dev`.
3. **Storage.** Work in a clone of the transferred repository. You need the owner's account id, from *Workers & Pages* or `npx wrangler whoami`. Then run:
   ```
   $env:CLOUDFLARE_ACCOUNT_ID = "<owner's account id>"    # PowerShell: wrangler then uses their account, not yours
   npx wrangler kv namespace create pc141-state
   npx wrangler d1 create pc141-app
   ```
   Put the new values in:
   - `config.py`: `CLOUDFLARE_ACCOUNT_ID`, `KV_NAMESPACE_ID`, `D1_DATABASE_ID`, `WORKER_URL`, and `GITHUB_REPO` (`<owner>/pc141-assistant`).
   - `cloudflare/wrangler.jsonc`: the KV `id` and the D1 `database_id`.
   - `frontend/config.js`: the Worker URL.

   `pytest tests` fails if these three files disagree. Then create the tables:
   ```
   npx wrangler d1 execute pc141-app --remote -c cloudflare/wrangler.jsonc --file storage/schema.sql
   ```
4. **Build token.** Create the "pc141 builds" token as an *account* token (*Manage account > Account API tokens*), with the permissions listed under *Settings outside the repo*. A token under your own profile would stop working once the owner removes you. Put it in `.env` as `PC141_API_TOKEN=…`.
5. **First deploy, from your machine.** Run `python cloudflare/build.py`, then `python cloudflare/deploy.py`.
   - The first build labels every PC141 section again (about 1,000 neurons) and fetches every Laurier page.
   - Check that `<new Worker URL>/api/status` answers.
6. **Workers Builds.** In *Worker `wlu-rag-api` > Settings > Build*, connect the repository with the settings listed under *Settings outside the repo*. GitHub asks the owner to install Cloudflare's app: approve it for `pc141-assistant` only. Then:
   - Add the `PC141_API_TOKEN` build variable.
   - Create the deploy hook, and save its URL as the `DEPLOY_HOOK_URL` secret.
   - The owner adds `REPORTS_GITHUB_TOKEN` (see *Report issues*).
   - Commit and push the changes from step 3. The build this starts should succeed.

   The deploy token Cloudflare creates here may belong to whoever connects the repository. Step 9 shows whether it does.
7. **Vercel.** Hobby accounts can't transfer projects to each other, so the owner imports the repository again:
   - Delete your Vercel project (*Settings > Advanced > Delete Project*) to free its name.
   - The owner opens *Add New > Project* and imports `pc141-assistant`. Vercel's GitHub app needs access to that repository only.
   - They name the project `pc141-assistant` and deploy. `vercel.json` sets everything else.
   - If the name is taken, they pick another. Then set `SITE_URL` in `config.py` to the new address and push, because the Worker refuses calls from any other site.
8. **Links.** Replace the old owner, account id, Worker URL and site address in README.md and MAINTAINING.md (the links at the top and *Settings outside the repo*). If the site address changed, update `USER_AGENT` in `indexer/build.py` too. `git grep -n -e NobodyKnowNothing -e nobodyknownothing -e 33f8b40a` finds them.
9. **Remove yourself, and prove nothing depends on you.**
   - The owner removes you from the Cloudflare account and, if they choose, as a GitHub collaborator.
   - They then upload a PDF as the README describes. A new *Built* time on the status page within about 5 minutes shows the builds work without you.
   - If the build fails with an authentication error, a token from step 4 or 6 belonged to you, and the owner creates a replacement.
10. **Clean up.** On your own account, delete the Worker `wlu-rag-api`, the KV namespace `pc141-state` and the D1 database `pc141-app`.

## Moving to a local server

The website, the API, the indexer and the PDF workflow stay the same. Only the hosting changes.

The server needs an NVIDIA GPU with at least 24 GB of memory. `gemma4:26b` takes 18 GB, and the embedding model and reranker (fastembed) take about 1.5 GB more. On a CPU the reranker alone takes minutes per question. With a 16 GB GPU, part of the model runs on the CPU (slow), and Ollama must be started with `OLLAMA_GPU_OVERHEAD=2500000000` to leave room for fastembed.

1. On the server, clone the repo and run `pip install -r requirements-dev.txt -r requirements-local.txt`. Install [Ollama](https://ollama.com) and `ollama pull gemma4:26b` (the name is in `config.LOCAL_MODELS`). Start Ollama with `OLLAMA_KEEP_ALIVE=-1`, so the model stays loaded: loading it takes minutes, which a student's first question would otherwise wait for.
2. While Cloudflare is still running, run `npx wrangler login`, then `python admin.py copy-state`. This copies the labels, the last index, the last build result and the reports into `state/`.
3. In `config.py`, set `MODELS = "local"` and `STATE = "local"`.
4. Run `python -m indexer` once. It re-embeds everything with the local embedding model, and relabels every course section, because the label model's name is different under Ollama.
5. Run `uvicorn app:app --host 127.0.0.1 --port 8000` as a service behind the university's HTTPS proxy, on the same machine. Set the proxy to add `X-Forwarded-For`. The per-visitor limit counts the address the proxy adds (the last one). Use `--host 0.0.0.0` only if the proxy is on another machine, and then let only the proxy reach port 8000: anyone else could send their own `X-Forwarded-For` header. Give the service the `REPORTS_GITHUB_TOKEN` environment variable to keep opening report issues.
6. Keep the GitHub upload workflow by having the server run `git pull` every few minutes. `app.py` notices changed PDFs within 5 minutes and rebuilds. Alternatively, make `files/` a shared folder.
7. Run `python eval/evaluate.py answers --results eval/results/local` (and `retrieval`, `rewordings`) and compare with `eval/results/` from the Cloudflare version. Then point the course link at the server.
8. Delete `cloudflare/`, `vercel.json` and `frontend/config.js` (`app.py` serves its own), and the three tests in `tests/test_config.py` that read them. Disconnect Workers Builds and Vercel.

**Tested Nov 2026** on a Google Colab T4 (16 GB), following the steps above, with labels made fresh instead of copied:
- `pytest tests` passes, and the API, the site, the per-visitor limit, reports, `admin.py` and the 5-minute `files/` watcher all behave as on Cloudflare.
- The local embeddings are identical to Workers AI's (cosine 1.0000), and the build finds the same 64 course and 535 Laurier sections.
- Retrieval found 26/26 course sections and 17/17 Laurier pages, and put 100/101 rewordings in the top 5 (Cloudflare: 25/26, 17/17, 100/101).
- Answers were checked for the first 13 of the 47 questions (Q1–Q13), then the run was stopped. All 13 were answered and cited the right course section (Cloudflare: 13 answered, 12 cited it). On the T4 an answer took 35–295 s, against about 6 s on Workers AI, because the part of the model that doesn't fit on its GPU runs on 2 CPU cores. A 24 GB GPU should hold the whole model, but that wasn't available to test: run step 7 in full on the real server.
