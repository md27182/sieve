# Sieve

Sieve collects publicly available data about what has happened in government:

- how money was spent, and where it came from
- which measures were voted on, and by whom
- why projects got delayed

**Starting point:** Los Angeles City Council, by scraping the council proceedings.

**Interface:** agents (including weaker models) query a local database, so a user's own LLM can answer questions like "why is this park dirty?" with cited evidence.

**`examples.md`:** sample user queries paired with the answers Sieve should give. It sets the target format: plain English, lead with the answer, short lines, a source on each claim (e.g. `[CF 26-1077]`). It's for format only, and some numbers in it are made up.

## Data sources: scrape limits (probed 2026-12-12)

- **Votes (CVVS)**: usable. `cityclerk.lacity.org` has no robots.txt. POST `cvvs/search/results.cfm` (filter values are quoted, e.g. `'All'`), then GET `resultsreport.cfm?sort=...` in the same cookie session to get a plain-text export with cf#, item, ayes/noes/absent, district and full description. Both cap at about 500 rows, so query one meeting at a time (`sessiondate` list goes back to 2003-07-01; about 2,786 meetings, about 1.5 hours). Results give counts only. Per-member votes: `member_new`/`member_old` with `vote=2` (No) or `3` (Absent) per member; Yes is the remainder. Detail text: `description.cfm?voteid=`.
- **311 (data.lacity.org)**: usable. `/resource/` API is allowed, crawl-delay 1. About 1.4M rows/year, and 50k rows per request works with no token (~43 MB). Rows already carry `cd` and `cdmember`, plus `nc` and lat/lon. Council districts: `pxeu-7j74` (15 features).
- **Budget / payroll (controllerdata.lacity.org)**: usable, Socrata, crawl-delay 1, updated weekly. `uyzw-yi8n` budget and expenditures, `3ctd-sjrm` expenditures by month, `g9h8-fvhu` payroll. data.lacity.org also has Open Budget appropriations FY2010-25 (`5242-pnmt`) and campaign expenditures (`5mrt-4zhe`).
- **PDFs (`cityclerk.lacity.org/onlinedocs/{yr}/...pdf`)**: fetchable on S3, but there's no directory listing, so URLs must come from somewhere else.
- **Meetings (PrimeGov)**: JSON works without auth, but robots.txt is `Disallow: /`. About 20 requests (one per year) get the meeting lists. Agenda contents need one more request per meeting, which means thousands.
- **Council files (LMS, lms.lacity.gov)**: about 170k files. robots.txt `Disallow: /` plus AWS WAF. Plain HTTP gets `202` + `x-amzn-waf-action: challenge`; a real headless browser (Playwright, honest UA) passes the JS step but then gets a "Let's confirm you are human" CAPTCHA (probed 2026-12-12), so automated pulls are stopped until the site allowlists us. The old CFMS search form loads but returns nothing. No council-file dataset on data.lacity.org.
- **STPOC (cao.lacity.gov)**: usable. No robots.txt, and the honest user-agent works (some generic fetchers get 403). The index `content/capital/stpoc/stpoc.cfm` links each quarterly meeting page, which has the agenda PDF plus each department's project status report PDFs. This is project status after Council approval. `sieve/stpoc.py` saves all PDFs to data/raw/cao/stpoc/ and extracts text with poppler (`pdftotext`, `pdfinfo`). Some PDFs are scans and need OCR. LADOT's quarterly report lists every project with ID (e.g. DOT192 = Ohio Ave), scope, cost, funding, % design and status.
- **Join key**: council file number (e.g. `24-0600`), present in CVVS rows.

## Data map

Mermaid version below; dashed edges are not yet confirmed. (A fuller page exists as a private Claude artifact, not yet shared.)

```mermaid
flowchart LR
  Meeting -- lists --> AgendaItem[Agenda item]
  AgendaItem -- cites cf# --> CF((Council file<br/>cf# join key))
  CF -- attaches --> Document
  Vote -- on cf# --> CF
  Member[Council member] -- casts --> Vote
  Member -. moves / seconds .-> CF
  Member -- represents --> District[Council district]
  R311[311 request] -- located in --> District
  Department -. resolves .-> R311
  Budget[Budget line] -. funds .-> Department
  CF -. amends .-> Budget
```

## Decisions

- Build a local database, filled by API pulls plus polite scraping (rate-limited, honest user-agent).
- Agents use it through a graph-shaped model, and it must work for weak models (Haiku-class), not just strong ones.
- Storage: LatticeDB (embedded graph) for connected records: council files, votes, members, districts, departments, budget lines, documents. Raw 311 rows go in a separate table store, with only summaries in the graph.
- Data store: raw archive (`data/raw`) and the database file live on pCloud (`pcloud:sieve`), not in git. `python -m sieve sync` uploads (add-only, checksum-checked); `python -m sieve sync-pull` fetches. Collaborators have view access to the pCloud folder; setup steps are in README.md.
- Language: Python.
- Scraping order: (1) Controller budget/expenditures, (2) council votes, (3) 311 stored raw on disk. Test a handful end to end before any bulk run; no large-scale scraping without explicit user authorization.
- Deferred: campaign contributions and project-delay causes (probably extracted from meeting records later, possibly with model calls).
- Acquire everything losslessly into the raw archive and avoid hardcoding (source details, column lists, schema). Loading only a subset into the database is fine for now.
- PrimeGov (lacity.primegov.com, meeting agendas): scrape despite robots.txt `Disallow: /` (user decision 2026-12-12). Honest UA, at most 1 request/s. This does not extend to other sites with logins or bot challenges.
- LMS (lms.lacity.gov, council files): allowed to pull (user decision 2026-12-12, with City Clerk permission; Clerk has no bulk interface yet). Real browser (Playwright) passes the WAF challenge as designed: no token forging, stealth plugins or IP rotation. Honest UA, one IP, at most 1 request/s. Stop at any CAPTCHA or block. Prefer the app's JSON API, saved raw. Test at 10/100/1,000 files before the bulk run.
