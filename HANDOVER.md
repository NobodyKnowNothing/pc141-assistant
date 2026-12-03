# Handing over the PC141 Assistant

These steps move the assistant onto accounts you own. Afterwards, you pay for the AI directly, and you or a TA can run and change the system without the original developer. Allow about 15 minutes to prepare and about an hour for the handover itself.

## What you will own

| Account | What it does | Cost |
|---|---|---|
| **GitHub** | Holds the code, the course PDFs and the reports students send with *This answer is wrong* | Free |
| **Cloudflare** | Answers students' questions with AI, and updates the assistant when a PDF changes | $5 USD a month (the *Workers Paid* plan). About 250 questions a day are included. Each question beyond that costs under a tenth of a cent. |
| **Vercel** | Shows the website students use | Free |

## Before the handover (about 15 minutes)

Use your wlu.ca email for all three accounts.

1. **GitHub:** create an account at <https://github.com/signup>. Send your username to the developer.
2. **Cloudflare:** create an account at <https://dash.cloudflare.com/sign-up> and confirm your email. If it asks you to add a website or domain, skip that step.
3. **Vercel:** sign up at <https://vercel.com/signup>. Choose *Hobby*, then *Continue with GitHub*.
4. **Optional:** to get GitHub Copilot free, apply as a teacher at <https://education.github.com/teachers>.
5. **Optional:** to run the assistant on your office computer, ask IT whether you can install programs on it.

## The handover (about an hour, with the developer)

The developer does the technical setup. You do the steps that need your password, your card or your approval. Only you type those.

1. **Accept the code.** The code is transferred to your GitHub account. Open GitHub's email and accept within a day, or the transfer expires.
2. **Grant temporary Cloudflare access.** In the Cloudflare dashboard, go to *Manage account → Members → Invite*. Enter the developer's email, choose the role *Super Administrator* and send the invitation.
3. **Switch on paid AI.** In Cloudflare, go to *Workers & Pages → Plans*, choose **Workers Paid** and enter your card. This removes the daily limit on questions.
4. **Approve Cloudflare's access to GitHub.** While the system is set up in your account (about 30 minutes), GitHub asks you to approve Cloudflare's access. Choose *Only select repositories* → `pc141-assistant`, then approve.
5. **Create the website.** Once the developer has deleted the old copy of the website, go to Vercel:
   1. Click *Add New → Project*, then *Import* next to `pc141-assistant`. If Vercel asks for access to GitHub, allow only `pc141-assistant`.
   2. Set *Project Name* to `pc141-assistant` and click *Deploy*.

   The address stays <https://pc141-assistant.vercel.app>. If Vercel says the name is taken, choose another and give the new address to the developer.
6. **Connect student reports.** Each *This answer is wrong* report becomes an issue in your GitHub repository. To allow this:
   1. In GitHub, click your profile picture → *Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token*.
   2. Name it `pc141 reports`. For *Expiration*, choose the longest option offered, and **put the expiry date in your calendar**.
   3. Under *Repository access*, choose *Only select repositories* → `pc141-assistant`. Under *Permissions*, set *Issues* to *Read and write*.
   4. Click *Generate token* and copy the token.
   5. In Cloudflare, go to *Workers & Pages → wlu-rag-api → Settings → Variables and Secrets*. Add a *Secret* named `REPORTS_GITHUB_TOKEN`, paste the token and save.
7. **Check that it works.**
   1. Open the [status page](https://pc141-assistant.vercel.app/status.html). It should show today's *Built* time and no warnings.
   2. Ask the assistant a question, click *This answer is wrong* under the answer, and send the report.
   3. Check that a new issue appears under *Issues* in your repository.
8. **Remove the developer's access.** In Cloudflare, go to *Manage account → Members* and remove the developer. To remove their GitHub access as well, open your repository and go to *Settings → Collaborators*.

## Handover test (on your own)

Before Phase 3, you or a TA should complete each of these without help. If any step fails, report it so these instructions can be fixed.

- [ ] **Add a PDF**, following *Updating the course PDFs* in [README.md](README.md). Within about 5 minutes, the status page should show a new *Built* time and list the document. This also confirms the system no longer depends on the developer's accounts.
- [ ] Ask a question that the new PDF answers, and check that the answer cites it.
- [ ] **Replace** that PDF, then **remove** it.
- [ ] Open a student report (*Issues*, label `report`), read it and close it.
- [ ] Find the bill: in Cloudflare, go to *Manage account → Billing*.
- [ ] Ask Copilot a question about the system (see the next section).

## Getting help from Copilot (or ChatGPT)

The repository includes instructions written for AI assistants (`AGENTS.md`). They tell Copilot, ChatGPT and similar tools how the system works, where the manual is and what not to break, so you can ask them in plain English.

**In the browser, with nothing to install:** open your repository on github.com and click the Copilot icon at the top. For example, ask:
- *"The status page shows this warning: … What should I do?"*
- *"A student reported this answer as wrong. Why did the assistant say it?"*
- *"Add Laurier's page on co-op to the assistant."*

On a paid Copilot plan, you can also hand a student report to Copilot: open the issue and set *Assignees* to **Copilot**. Copilot proposes a fix as a *pull request*. Students see no change until you click *Merge*.

About Copilot's plans:
- Copilot Free limits how many requests you can make each month.
- Verified teachers can get Copilot Pro free through GitHub Education. GitHub paused new Pro sign-ups in April 2026, so check what it currently offers.
- ChatGPT's Codex can also work on the repository, and it reads the same instructions.

**On your office computer:**
1. Install these four programs, or ask IT to:
   - [Python](https://www.python.org/downloads/). On the installer's first screen, tick *Add python.exe to PATH*.
   - [Git](https://git-scm.com/downloads)
   - [Node.js](https://nodejs.org), the LTS version
   - [Visual Studio Code](https://code.visualstudio.com)
2. Open Visual Studio Code. Sign in with your GitHub account (the person icon at the bottom left), and turn on Copilot when asked.
3. Press *Ctrl+Shift+P*, type `Git: Clone` and choose *Clone from GitHub*. Pick `pc141-assistant`, choose a folder for it and open it.
4. Open Copilot Chat (*Ctrl+Alt+I*) and switch it to *Agent*. Type: *"Set this project up on this computer by following 'Working on a computer' in MAINTAINING.md, then run the tests."* Approve the commands it asks to run. When a browser opens for Cloudflare, sign in and click *Allow*.
5. To try the assistant on your computer, ask Copilot: *"Start the assistant on this computer."* It opens at <http://localhost:8000>.

Changes made on your computer reach students only once they're uploaded to GitHub, and Copilot asks before doing that.

## What needs attention, and when

| When | What to do |
|---|---|
| Whenever course documents change | Upload, replace or delete PDFs, as described in README.md. |
| Every month | Nothing: Cloudflare charges your card about $5 USD. |
| The token's expiry date in your calendar | Repeat handover step 6 with a new token. Until then, students' reports are still saved, but no issues appear for them. |
| First week of each September | Open the status page. The new Academic Calendar is picked up automatically. If a warning appears, ask Copilot about it. |
| Whenever the status page shows a warning | Paste the warning into Copilot, or look it up in MAINTAINING.md. Students keep getting answers from the last working version in the meantime. |

**Where things are:** the [website](https://pc141-assistant.vercel.app) and its [status page](https://pc141-assistant.vercel.app/status.html). README.md explains how to update the PDFs. MAINTAINING.md is the technical manual, for a TA or for Copilot.
