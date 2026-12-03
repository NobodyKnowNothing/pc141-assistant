# Instructions for AI assistants

This repository is the PC141 Course Assistant: a website where PC141 students at Wilfrid Laurier University ask questions about the course, answered from the course PDFs in `files/` and from official Laurier pages, with every statement cited.

The person asking you for help is most likely the course's lab coordinator or a TA, not a programmer. So:
- Explain in plain words what you will change, what students will notice, and how to undo it.
- Ask before anything that publishes, deletes or costs money.
- If you're not sure how something works, read the docs below before guessing.

## Read first
- [README.md](README.md): what the system does, how to update the course PDFs, and where each part of the code is.
- [MAINTAINING.md](MAINTAINING.md): routine tasks, what every status-page warning means and how to fix it, how the automatic updates work, the limits and costs, settings kept in the Cloudflare, Vercel and GitHub dashboards, and how to run it on a computer.

## Rules
- **The `vercel-deploy` branch is what students use.** A push to it is live within about 5 minutes. Make changes on a new branch and open a pull request for the owner to merge. Push straight to `vercel-deploy` only when the person asks you to.
- **Run the tests before every commit:** `python -m pytest tests` (on Windows: `.venv\Scripts\python -m pytest tests`). They all must pass. They need no network and no Cloudflare access.
- **Course PDFs go only in `files/`.** The file name, without `.pdf`, is the citation students see. Don't rename, edit or delete a PDF unless the person asks.
- **Never commit secrets** (`.env`, API tokens, passwords). Tokens live in the Cloudflare dashboard, as described in MAINTAINING.md › *Settings outside the repo*.
- **Keep the exact versions in `requirements.txt`.** A different `pypdf` extracts slightly different text, which makes every section be labelled and embedded again.
- **Some settings live in three files that must agree:** the Cloudflare ids and Worker URL in `config.py`, `cloudflare/wrangler.jsonc` and `frontend/config.js`. `tests/test_config.py` checks them.
- **Keep the repository private.** Student reports can contain students' own words. Don't copy a report's contents anywhere public.
- **Keep README.md and MAINTAINING.md true.** When a change alters how something works or what someone has to do, update them in the same pull request.

## Common requests
| The person says | Where to look |
|---|---|
| "The status page shows a warning" | MAINTAINING.md explains each warning and its fix, mostly under *The new Academic Calendar each September* and *Add, replace or remove a course PDF*. |
| "A student reported a wrong answer" (a GitHub issue labelled `report`) | MAINTAINING.md › *Read the answers students marked wrong*. |
| "Add or remove a Laurier page" | `LAURIER_PAGES` in `config.py`. Calendar pages take a `calendar` list of link titles, not a `url`. |
| "Change how many questions a student can ask" | The limits in `config.py`, and MAINTAINING.md › *Limits*. |
| "Run it on this computer" | MAINTAINING.md › *Working on a computer*. |
| "Reports stopped appearing as issues" | MAINTAINING.md › *Settings outside the repo* › *Report issues*. The token has usually expired. |
| "Move it to another account or person" | MAINTAINING.md › *Moving to someone else's accounts*. |
| "Run it on our own server" | MAINTAINING.md › *Moving to a local server*. |
