# Jenkins Pipeline Chain

A local dashboard that chains Jenkins jobs together: trigger the first job, poll it to
completion, optionally merge a linked GitLab merge request, then trigger the next job -
repeated across as many jobs as you link. On failure it auto-retries a configurable
number of times, then pauses and waits for you to click **Retrigger**.

Built to drive pipelines like:

```
DoseWatch / dosewatch-all / release/2026.2.0
  -> (merge MR)
DoseWatch / dosewatch-deliverables / release/2026.2.0
```

## Start on Windows

Double-click `start_dashboard.bat`. It creates `.venv`, installs dependencies, and opens
the dashboard in your browser on a free local port.

## Configure

Copy `.env.example` to `.env`, or fill in the **Settings** tab in the dashboard once it's
running:

- `JENKINS_USER` / `JENKINS_API_TOKEN` - from Jenkins > your user > Configure > API Token. Use the API token, not your Jenkins password. You can also set these in the dashboard's **Settings** tab; saved credentials take effect immediately.
- `JENKINS_ALLOWED_ORIGINS` - optional comma-separated base URLs for additional Jenkins instances. The configured `JENKINS_DEFAULT_ORIGIN` is always allowed.
- `GITLAB_TOKEN` - a GitLab personal access token with `api` scope (needed to merge MRs;
  leave blank if you never want auto-merge).

The Settings tab has separate **Test Jenkins login** and **Test GitLab login** buttons.
Save new credentials first, then use each button to see the authenticated account. These
checks do not start a build or merge request. Saved tokens are never displayed.

Credentials are written to this app's own `.env` (excluded by `.gitignore`) and are only
ever used server-side.

## How it works

1. **Chains** tab - define an ordered list of Jenkins job URLs (multibranch branch job
   URLs work as-is, paste them straight from the browser address bar). Each step can
   optionally carry a GitLab merge request URL: when that step's Jenkins build succeeds,
   the tool merges that MR before moving to the next step.
2. Click **Run** on a chain. If any step has a linked MR, you're asked once whether this
   run is allowed to auto-merge; otherwise each merge step pauses in the **Runs** tab for
   you to click **Merge & continue**.
3. The **Runs** tab polls live: each step shows queued/running/success/failed, the Jenkins
   build number and console link, and the linked MR. Runs auto-refresh every 4 seconds.
4. A completed unsuccessful Jenkins build can be retried automatically up to
   `JENKINS_MAX_RETRIES` times (with a delay between attempts); after that the run pauses
   with a **Retrigger** button. Authentication, permission, URL, and monitoring errors
   pause for review instead of starting another build automatically. Temporary polling
   failures retry the same saved queue item/build; an ambiguous trigger response asks you
   to check Jenkins before retriggering. A failed GitLab merge pauses the same way.
   **Skip step** moves on without retrying, in case you resolved it manually outside the tool.
5. When a step's build succeeds, the tool reads the exact branch and commit Jenkins
   actually built (from the build's git metadata) and shows it next to that step. If the
   step has a linked MR, merging is **pinned to that exact commit** by default: if someone
   pushed new commits to the source branch after the build started, GitLab refuses the
   merge instead of silently merging code Jenkins never tested. After merging, the tool
   also waits for the MR's target branch to actually advance to the merge commit before
   moving on to the next step (so a job that builds off that branch doesn't start against
   stale code). Both behaviors are per-step checkboxes if you need to turn them off.
6. In the chain editor, use **Search** next to the Jenkins job field to look up jobs by
   name (Jenkins' own search index) instead of copy-pasting URLs, and **Search** next to
   the MR field to list a GitLab project's open merge requests once you've entered its
   project path.
   When starting a chain, running builds for the same Jenkins job are reused by default.
   Select **Start new builds for this run** only when you need fresh builds. Otherwise,
   any active build of that exact Jenkins job is reused. Secret values should remain in
   Jenkins credentials.

7. **Merge tracker** tab - a read-only overview of every GitLab MR linked from any saved
   chain (deduplicated), showing state (Merged / Ready / Pending / Blocked / Error),
   conflicts, pipeline status, which chain steps use it, and for merged MRs whether the
   merge commit has actually reached the target branch. It queries GitLab live when you
   open the tab or click **Refresh**, and re-queries every 30 seconds while the **Live**
   checkbox is ticked (only while that tab is open and the browser tab is visible; it
   never overlaps requests, and an idle dashboard makes no GitLab calls). It is not tied
   to the 4-second runs poll. It never merges or
   changes anything. A failing lookup for one MR shows as an error row without hiding the
   rest. Needs a GitLab token. Switch the view to **By release** to group the MRs by
   target branch (e.g. `release/2026.3.0`) with merged/pending/blocked counts and a
   per-repo breakdown; a release shows **Complete** only when every linked MR is merged
   (closed-unmerged and errored MRs never count as done).

Chain definitions persist in `data/chains.json`. Every run (in progress, paused, or
finished - last 200) is checkpointed to `data/runs.json` after each state change, not
just at the end. If the dashboard process is restarted or killed while a run is active,
it reloads that run on the next startup and reconnects to whatever Jenkins queue item or
build was already in flight instead of triggering a duplicate - a run only actually stops
progressing if you `Cancel` it.

## Developer commands

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8790
```

FastAPI API documentation is available at `http://127.0.0.1:8790/docs` while running.
