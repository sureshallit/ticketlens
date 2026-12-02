# Image vulnerability scan (Grype)

The API image is scanned with [Grype](https://github.com/anchore/grype) on every pipeline run
(`.github/workflows/ci-cd.yml`). The results are uploaded to GitHub code scanning (the Security tab) and
kept as a build artifact. This folder holds the scan of the image deployed during the assessment.

| | |
|---|---|
| Image | `ticketlens-api:47cb3e3` (ECR); base `python:3.14-slim` = Debian 13.8, Python 3.14.10 |
| Scanned | 2 Dec 2026 with Grype 0.122.1; vulnerability database built 2 Dec 2026 06:27 UTC |
| Files | [`grype-47cb3e3.txt`](grype-47cb3e3.txt) (table, sorted by risk), [`grype-47cb3e3.json`](grype-47cb3e3.json) (full report) |

## Result

| Severity | Findings | Fix available | Debian: won't fix / no fix yet |
|---|---|---|---|
| Critical | **0** | – | – |
| High | 83 | 1 | 82 |
| Medium | 76 | 8 | 68 |
| Low | 13 | 3 | 10 |
| Negligible / Unknown | 58 | 1 | 57 |
| **Total** | **230** | **13** | **217** |

## What it means

- **No findings are in the application's Python dependencies** (FastAPI, SQLAlchemy, boto3 and the rest). All
  230 are in the base image: Debian packages (OpenSSL, glibc, gcc runtime libraries, ncurses, perl, util-linux)
  and the CPython interpreter itself.
- **217 of the 230 have no fix to install.** Debian has marked most of them "won't fix" (minor, or not
  exploitable as packaged); the rest have no fixed package yet. Rebuilding the image doesn't remove them.
- **13 have a fix.** The most important is CPython 3.14.10 → 3.14.11 (one High). Rebuilding on the latest
  `python:3.14-slim` picks these fixes up, and the pipeline rebuilds the image for every release.
- The table's **EPSS** column is the probability that a vulnerability is exploited in the next 30 days. The
  highest here is about 1%, which is why the table is sorted by risk rather than by severity alone.
- These findings are recorded, not fixed, as agreed for the assessment.

## How to reduce them (not done here)

1. **Rebuild regularly** on the newest base image, for example with a weekly scheduled pipeline run, to pick up
   every fix as soon as it's available.
2. **Use a smaller base image.** A distroless Python image or Chainguard's `python` image has no shell, perl,
   ncurses or package manager. That removes most of these packages, and so most of the findings.
3. **Gate the build on what matters.** Fail the pipeline on *Critical with a fix available*
   (`grype --fail-on critical --only-fixed`), and track the rest in a `.grype.yaml` ignore list with expiry dates.

## Run it yourself

```bash
bash security/grype/scan.sh                       # scans ticketlens-api:local
bash security/grype/scan.sh <image:tag>           # any local image
```
