# Legal and ethical ground rules for the crawler

**This is not legal advice.** It is a research lead's summary for planning. Before anything is sold, shared outside the team, or run at scale, a lawyer who practises in this area (US and EU) should review it. Items marked **[memory]** are from general knowledge and were not re-read this session; items marked **[observed]** come from this session's probes.

## 1. The operating rule already adopted

One identified client (`pharma-talent-atlas research (github.com/EmmaZhao422/pharma-talent-atlas)`), at most one request every two seconds per host, public pages and public posting APIs only, no login, and **no workaround of any access check**: no spoofed browser User-Agent, no solving of JavaScript/cookie challenges, no rotating proxies. When a host answers with a challenge (Workday's HTTP 429 "Security Check"), the crawler records "gated" and stops. Everything below explains why that rule is the right one and what it still leaves open.

## 2. robots.txt

- The Robots Exclusion Protocol (RFC 9309, https://www.rfc-editor.org/rfc/rfc9309) is a voluntary convention; the RFC itself says the rules are not a form of access authorisation. Courts have nonetheless treated ignoring it as evidence of bad faith, and following it costs little. **[memory for the case-law point]**
- What the probes found **[observed]**, which shows why it must be read per host and per path:
  - Boehringer Ingelheim: `Disallow: /services/`. The RSS feed at `/services/rss/job/` works technically and returns full descriptions, but it is disallowed. Use the sitemap and `/job/` pages instead.
  - Incyte: `careers-incyte.icims.com/robots.txt` is `User-agent: * / Disallow: /`. The company's own `careers.incyte.com` allows everything with `crawl-delay: 5`. Use only the latter, at 5 s.
  - Eightfold sites (Teva, BMS): `Disallow: /` followed by explicit `Allow:` lines for `/careers`, `/api/apply`, `/api/pcsx` and a `Sitemap:` line. The job routes are allowed; everything else is not.
  - Workday hosts that answered: `Allow: /{site}/`, `Disallow: /refreshFacet/`, and a `Sitemap:` line per site.
  - Phenom sites (UCB and others) disallow apply, job-cart, chatbot and tracking paths; job pages and sitemaps are allowed.
- Rule: fetch and cache robots.txt per host daily, evaluate every URL against it for our User-Agent before fetching, honour `Crawl-delay`, and treat a missing or unreadable robots.txt conservatively (Chugai and Shanghai Pharma returned 404).

## 3. Terms of service

- No site's terms were read this session; that is an open task (**UNVERIFIED** for all 50). Read at least: the terms linked from each career site, Workday's site terms, SmartRecruiters' API terms, and the Greenhouse and Lever posting-API documentation.
- Why it matters: in the US the realistic claim against a polite public-data crawler is breach of contract, not hacking. Whether "browsewrap" terms bind a visitor who never logs in or clicks "agree" is fact-specific. **[memory]**
- Practical stance: never create an account, never click through an agreement with the crawler, never use a logged-in session. Prefer routes the site publishes for machines (sitemaps listed in robots.txt, schema.org JobPosting markup meant for search engines, documented public posting APIs).

## 4. US case law in plain terms

- **Van Buren v. United States (US Supreme Court, 2021).** The Computer Fraud and Abuse Act's "exceeds authorized access" is about entering parts of a system that are off-limits to you ("gates-up-or-down"), not about misusing access you have. Opinion: https://www.supremecourt.gov/opinions/20pdf/19-783_k53l.pdf **[memory; link not re-opened]**
- **hiQ Labs v. LinkedIn (9th Circuit, opinion of 18 April 2022 after remand).** Scraping data that is publicly viewable without logging in probably does not violate the CFAA, because there is no "gate" to break through. Two things people forget: this was a preliminary-injunction ruling, and hiQ later **lost on contract**: the district court found in November 2022 that it had breached LinkedIn's User Agreement, and the case ended in December 2022 with a judgment against hiQ and a permanent injunction. So "public scraping is legal" is too strong; "public scraping is probably not computer crime, but can still be a contract breach" is closer. **[memory]**
- **Meta Platforms v. Bright Data (N.D. Cal., Judge Chen, 23 January 2024).** Summary judgment for Bright Data on Meta's contract claim: Meta's terms, as written, did not bar logged-off scraping of public data, since they governed "use" by account holders. Meta dropped the rest of the case shortly after. It is one district-court reading of one company's terms, not a general licence. Coverage found by search, not opened: https://techcrunch.com/2024/01/24/court-rules-in-favor-of-a-web-scraper-bright-data-which-meta-had-used-and-then-sued and https://blog.ericgoldman.org/archives/2024/01/game-on-bright-data-scores-major-victory-in-web-scraping-dispute-with-meta-guest-blog-post.htm **[search]**
- **What follows for this project.** The defensible zone is: public, logged-out, no technical barrier bypassed, modest load, facts rather than wholesale republication. A bot challenge is a technical barrier; defeating it moves the conduct toward the "gate" these cases turn on and toward circumvention and server-burden claims. That is the legal reason behind the "record gated and stop" rule.

## 5. Copyright and database rights

- Facts (title, location, requisition id, dates, counts) are not protectable in the US; the prose of a job description may be. **[memory]**
- EU: Directive 96/9/EC gives database makers a sui generis right against extraction of substantial parts (https://eur-lex.europa.eu/eli/dir/1996/9/oj). Directive (EU) 2019/790 has text-and-data-mining exceptions: Article 3 for research organisations, Article 4 for anyone unless the rightsholder has reserved rights in a machine-readable way (https://eur-lex.europa.eu/eli/dir/2019/790/oj). In *Ryanair v PR Aviation* (CJEU, C-30/14, 2015) the Court held that where a database is not protected by the Directive, the owner can still restrict use by contract. **[memory]**
- Practical stance: store full text privately for analysis; publish and sell derived data (tags, counts, durations, links back to the original posting), not the descriptions. An academic affiliation strengthens the Article 3 position; a startup relies on Article 4 and must honour opt-outs.

## 6. GDPR and personal data

Job ads are mostly not personal data, but the probes found personal data in three places **[observed]**:

1. **SmartRecruiters API (AbbVie):** every posting carries `creator.name` (the recruiter), an avatar URL, and custom fields "Hiring Manager" (full name plus employee number) and "Hiring Manager Title".
2. **Description text (Boehringer Ingelheim):** "Your HR Recruiting Manager for this position is [name]", plus HR phone numbers and mailboxes.
3. **Contact e-mail addresses** in descriptions generally.

GDPR (https://eur-lex.europa.eu/eli/reg/2016/679/oj) applies to these even though they are public. Collecting them needs a lawful basis and triggers the duty to inform the person (Article 14) unless a narrow exemption applies. **[memory]** The project has no use for recruiter identities, so the clean answer is not to hold them:

- Drop `creator`, hiring-manager fields and avatar URLs at ingest, before anything is written to the raw store. The fixtures in `fixtures/p2/` are already redacted this way.
- Run an e-mail/phone/"contact: Name" scrubber over description text before storage; keep a hash if deduplication needs it.
- Never build person-level tables (recruiters, hiring managers). Never join to LinkedIn or similar.
- Write a one-page data-protection note (purpose, legal basis, retention, contact) and publish it at the URL in the User-Agent. If the work sits in a university, ask the ethics board/DPO whether review is required.

## 7. Load and etiquette

- At most 1 request per 2 s per host; honour larger `Crawl-delay` values; one connection per host; back off exponentially on 429/503 and stop for the day after repeated failures.
- Poll list endpoints and sitemaps daily; fetch a job page only when it is new or its hash/lastmod changed. Estimated steady state for 36 reachable companies is a few thousand requests a day in total.
- Identify honestly, give a contact URL, and answer if an employer asks to be excluded: keep a per-company kill switch in the registry.
- Avoid Workday's weekend maintenance windows (a "Workday is currently unavailable" page was served on several hosts on Saturday 2026-12-12 around 09:20–09:35 UTC).

## 8. What must not be done

1. Bypass, solve or route around any bot check, login wall, rate limit or IP block; no proxy pools, no headless-browser disguises, no forged headers.
2. Fetch paths disallowed by robots.txt (including convenient ones such as the SuccessFactors RSS feed on BI's site or iCIMS hosts that disallow everything).
3. Scrape LinkedIn, Indeed, Glassdoor or other boards whose terms forbid it; they are not needed.
4. Store or publish recruiter and hiring-manager names, e-mails, phone numbers or photos.
5. Submit applications, create candidate accounts, or call "apply", "refer" or talent-community endpoints.
6. Republish or sell full job-description text without legal review.
7. Present coverage as complete. The registry says which companies are missing and why; reports must too.
8. Use the cloud browser to fetch what the honest shell client was refused. For the record: early in this session, before the lead set the shell-only rule, the cloud browser loaded a handful of public URLs (SmartRecruiters and Eightfold API calls, robots.txt files, Workday pages that showed a maintenance notice, and Boehringer Ingelheim's RSS feed). The RSS fetch was a mistake in ordering: it was requested in the same batch as that site's robots.txt, before the `Disallow: /services/` line had been read. It was not repeated and nothing from it is stored. After the rule was set, the browser was not used to get around any gate.
