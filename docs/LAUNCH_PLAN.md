# Code Visualizer Launch Plan

Dec 3, 2026 · Abdelrahman Ahmed

A copy of the [live plan](https://claude.ai/artifact/DSVdErn6sLrdntz8RTy7Rh) as of Dec 3, 2026. Edit the live plan first, then copy the change here.

## Summary

Launch in four phases: a faster core, a public beta, signature features, then classroom scale. The groundwork is merged already: the sandbox, public mode, the C++ build cache and compact recordings. What is left is speed at scale, day-to-day operations and the features that make it stand apart.

- **Speed:** run Python in the visitor's browser, keep sandboxes warm, cache repeat runs, and cut the fixed 0.4 s that gdb adds to every C++ run.
- **Deployment:** one Docker image on ordinary cloud VMs behind a CDN, with per-visitor limits shared across servers, monitoring and a staging copy.
- **Unique:** other tools replay a run; Code Visualizer should answer questions about it. "Why does this variable hold 7?" and "Where does my run first differ from a correct one?" should each be one click. A live class mode built on Predict completes the set.

## Targets

Gate 1 passed on Dec 3, 2026 with one miss: 8 of the 9 targets measured are met, and the C++ step limit moves to Phase 4 (cheaper C++ steps). Opening a 10,000-step recording and uptime are measured in Phases 3 and 2.

| Measure | Start of Phase 1 | After Phase 1 | Launch target | Main lever |
| --- | --- | --- | --- | --- |
| Small Python run (35 steps), server time | 72 ms | 11.7 ms | 30 ms; no server at all when run in the browser | Warm sandboxes; Python in the browser |
| Python loop, 1,806 steps | 242 ms | 113 ms | 150 ms | Warm sandboxes; lighter recorder |
| Python capacity per 4 cores | 58 small runs/s | 140 runs/s | 120 runs/s | Warm sandboxes |
| C++ repeat run (22 steps, cached build) | 0.46–0.53 s | 0.13 s | 0.25 s | Faster gdb start; warm gdb |
| New C++ program with bits/stdc++.h | 1.2 s (0.5 compile + 0.45 record) | 0.55 s | 0.8 s | Faster gdb start |
| C++ loop, 805 steps | 1.07 s | 0.54 s | 0.6 s | Cheaper C++ steps |
| C++ step limit | 2,000 (about 4.5 s) | 2,000 (about 3.6 s); 5,000 would take about 9 s | 5,000 in under 5 s | Cheaper C++ steps |
| Same program, second visitor | full run again | 1.4 ms | under 50 ms | Repeat-run cache |
| Click Run to first picture (small Python) | about 1.0 s | 57 ms, browser and server on one computer | 0.4 s | All of the above |
| Open a 10,000-step recording | 0.72 s, 146 MB memory | not measured yet | page never freezes, under 80 MB | Unpack off the main thread |
| Uptime | not deployed yet | not deployed yet | 99.5% a month, alert within 5 min | Monitoring |

Both columns were timed on Dec 3, 2026 in a 4-core container with the sandbox on; the first used the M4 report (docs/frontend/PERF\_REPORT.md) for the browser rows, and `python -m backend.targets_bench` reruns every row of the second. The first screen's JavaScript also fell from 397 KB to 270 KB (126 to 85 KB gzipped), and gzip already shrinks a 1,806-step recording from 3.6 MB to 0.05 MB.

## Faster runs

Running Python in the browser gives the biggest win: it takes Python off the servers entirely. The rest cut fixed costs that every run pays today.

| Change | How | Expected gain | Effort |
| --- | --- | --- | --- |
| Python in the browser | Run the existing recorder (worker.py) on Pyodide, which is CPython built for WebAssembly, inside a Web Worker. Keep the server path as the fallback. | No server time, queue or limits for Python; works offline after the first visit | Large |
| Warm sandboxes | Start sandboxed Python workers and gdb sessions ahead of time. Each still serves one run and exits, so isolation does not change. | Small Python run 72 → about 30 ms; about 50 ms off each C++ run | Medium |
| Repeat-run cache | Key: language, source, input, limits and recorder version. Programs that read the clock or random numbers are not cached. | A class example opened 100 times costs one run | Small |
| Faster gdb start | Profile the fixed 0.43 s. Add a gdb index to builds (-ggnu-pubnames, -Wl,--gdb-index). Load only the printers a program needs. | C++ repeat run 0.5 → about 0.25 s | Medium |
| Cheaper C++ steps | Read each heap block with one memory read. Decode again only blocks whose bytes changed. Cache type layouts. | 2,000 heap-heavy steps: 4.5 → under 2 s; the limit can rise to 5,000 | Large |
| Lighter Python recorder | Try sys.monitoring (PEP 669) in place of sys.settrace. Keep it only if it is 20% faster or more. | Up to 20–30% on long loops, to be measured | Medium |
| Streamed answers | Send steps while they are recorded, so the viewer can show step 1 before the run ends. | First picture of a long C++ run in about 0.5 s instead of 4.5 s | Large |

The gains are estimates from today's timings. Each change ships with before-and-after numbers from backend/bench.py. Pyodide is a download of several MB on the first visit; the browser caches it afterwards. It runs roughly 1.5–3× slower than native Python (an approximate figure), so very long runs can still go to the server.

## Faster viewer

Stepping is already smooth at 10,000 steps, with no long tasks in the M4 report. The work left is first load and phones.

| Change | How | Expected gain | Effort |
| --- | --- | --- | --- |
| Split the bundle | Load the editor, the growth chart, the call tree and export only when they are opened. Today the page ships 397 KB of JavaScript before compression. | About half the JavaScript on the first screen (estimate) | Small |
| CDN with long caching | Serve the built page from CDN edges with Brotli. Hashed files are cached for a year; index.html is never cached. | Fast first load anywhere; repeat visits come from the browser cache | Small |
| Unpack off the main thread | Unpack compact recordings (up to 64 MB unpacked) in a Web Worker. | The page never freezes while a large recording opens | Medium |
| Unpack per step | Keep events compact in memory and expand only the step on screen and its neighbours. | A 10,000-step recording drops from 146 MB to under 80 MB; works on low-end phones | Medium |
| Works offline | A service worker keeps the app, the example recordings and Pyodide. | Second visit opens at once; usable in labs with weak internet | Small |
| Speed budget in CI | Run perf/measure.mjs on every pull request, with limits on bundle size, load time and p95 step time. | Speed cannot quietly get worse | Small |

## Deployment

Start on one ordinary cloud VM behind Cloudflare, then add servers behind a load balancer as traffic grows. The sandbox needs kernel features that most serverless platforms block, so plain VMs are the safe choice.

```mermaid
flowchart TB
    browser["<b>Visitor's browser</b><br/>Viewer: replay, Predict, Ask the recording<br/>Python recorded here on Pyodide, with no server<br/>A service worker keeps the app and examples offline"]
    edge["<b>Cloudflare edge</b><br/>CDN for the built page: Brotli, cached for a year<br/>Rate limits and Turnstile on /api; DDoS shield<br/>HTTPS for every request"]
    subgraph runners["Runner VMs: one Docker image, 1 to N copies"]
        api["<b>API (FastAPI)</b><br/>Limits, queue, cache<br/>Sends compact answers"]
        sandbox["<b>Sandbox per run</b><br/>bubblewrap: no network<br/>g++, gdb, build cache"]
    end
    redis["<b>Redis</b><br/>Per-visitor limits, shared<br/>Repeat-run cache"]
    storage["<b>Object storage</b><br/>Share links and recordings<br/>Stored only on Share"]
    ci["<b>GitHub Actions</b><br/>Build the image, run all tests<br/>Staging, then sandbox tests<br/>Then production"]
    monitoring["<b>Monitoring</b><br/>Runs, time, queue, refusals<br/>Uptime check every minute<br/>Browser errors, never code"]
    browser -- "page files and API calls" --> edge
    edge -- "C++ runs and fallback Python runs" --> runners
    runners --> redis
    runners --> storage
    ci -- deploys --> runners
    runners -- metrics --> monitoring
```

A visitor's Python stays in the browser unless Pyodide fails to load. C++ runs, and Python runs that fall back to the server, pass through Cloudflare to a runner, each in its own sandbox.

| Host option | Works with the sandbox? | When to use it |
| --- | --- | --- |
| Ordinary cloud VM (Hetzner, DigitalOcean, AWS EC2, Google Compute Engine) | Yes: full control of the kernel settings bubblewrap needs | Recommended. Start with one 4 vCPU / 8 GB VM in Frankfurt, close to Egypt, the Gulf and Europe |
| Fly.io Machines | Likely, since each machine is a small VM with its own kernel; test first | Later, for runners in more regions with little set-up |
| Kubernetes (GKE, EKS) | Yes, with a custom seccomp profile on the nodes | Not before about 50,000 runs a day |
| Serverless containers (Cloud Run, Fargate, Render, Railway) | Often no: most block the namespaces and mounts bubblewrap needs | Avoid for runners |
| Static hosting (Cloudflare Pages, Netlify) | Not needed for the page | Optional: serve the built page from there instead of the VM |

### Free and lowest-cost start

Your Student Pack includes Azure for Students ($100, no card) but no DigitalOcean offer, so the first server goes on Azure, behind Cloudflare's free plan. An Azure VM is an ordinary x86 server, so the recorder runs as it is. Oracle's free Arm server stays as a $0 fallback.

| Option | What you get | Monthly cost | Catch |
| --- | --- | --- | --- |
| Oracle Always Free, Arm (Ampere A1) | 2 cores and 12 GB, running all the time; enough for the pilot | $0 | The C++ recorder needs Arm support. A server idle for 7 days (95th-percentile CPU under 20%) can be reclaimed. Sign-up needs a card |
| University server + Cloudflare Tunnel | A spare Linux machine at the university, published without opening ports | $0 | Uptime depends on that machine and the campus network; needs IT approval |
| GitHub Student Developer Pack | Azure for Students, $100 with no card; a free domain for a year | $0 for about a year | No DigitalOcean offer in your pack; a student Azure subscription may allow only some regions |
| AWS Free plan | $100 credit, plus up to $100 more for trying services | $0 for 6 months | The free plan ends after 6 months |
| Google Cloud e2-micro | 1 small VM (1 GB) in a US region, 30 GB disk | $0 | Too small for C++; far from Egypt; only 1 GB of North American traffic is free |
| Contabo Cloud VPS 10 | 3–4 cores, 8 GB, in the EU | about €4.50–5.50 | Shared cores, so speed varies |
| Hetzner CX23 or CAX11 | 2 cores, 4 GB | about €5.50–6.50 after the 2026 price rises | New orders were blocked at times in Sep–Oct 2026 |

In every option, Cloudflare's free plan covers the CDN, HTTPS, DDoS protection and Turnstile (unlimited checks, up to 20 widgets).

Recommended path:

1. **Claim Azure for Students** from the pack: $100 of credit with no card, for students aged 18 and over.
2. **One server:** Ubuntu 24.04, x86, in the nearest region the student subscription allows (Europe or the UAE are closest to Egypt). If the subscription includes free burstable VM hours, start on one of those (about 1 GB of memory) with 4 GB of swap; otherwise take 2 processors and 4 GB. In the load test, 2 cores held 1.5× the pilot's peak, which covers the pilot; Gate 2's 3× test needed 4 cores. $100 over a year is about $8 a month, so watch the spending page.
3. **A free domain** from the pack: Name.com (.dev, .app, .live and others), Namecheap (.me) or .TECH, each free for one year. Point it at Cloudflare's free plan.
4. **Follow deploy/README.md:** setup.sh prepares the server, and update.sh deploys it behind a Cloudflare Tunnel, with no open web port. Per-browser limits for shared campus addresses are already done.
5. **When the credit ends:** move to Oracle's free Arm server (after the Arm port; it needs a card) or a €5–6 VM. Once Python runs in the browser (Phase 3), the page can move to GitHub Pages for free.

These figures come from web searches on Dec 3, 2026. This session could not open the providers' pages, and reports disagree in places: Oracle halved its Arm allowance from 4 cores and 24 GB in August 2026, but some Oracle pages still show the old figure. Check each before signing up: [Oracle Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm), [report on Oracle's cut](https://infoq.com/news/2026/07/oracle-cloud-free-tier-limits/), [GitHub Student Developer Pack](https://education.github.com/pack), [DigitalOcean for students](https://www.digitalocean.com/github-students), [Azure for Students](https://azure.microsoft.com/free/students/), [AWS Free plan](https://aws.amazon.com/about-aws/whats-new/2025/07/aws-free-tier-credits-month-free-plan), [Google Cloud free tier](https://docs.cloud.google.com/free/docs/free-cloud-features), [Contabo pricing](https://contabo.com/en/pricing/), [Hetzner price changes](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/), [Turnstile plans](https://developers.cloudflare.com/turnstile/plans).

### What the Student Pack covers

Beyond the server, your pack covers the domain, monitoring and phone testing for the first year, so the pilot costs nothing.

| Need | Offer in your pack | Used for |
| --- | --- | --- |
| Server | Microsoft Azure: $100 credit, no card (18+) | The first server |
| Domain | Name.com free domain (.dev, .app, .live, .software and more), Namecheap .me or .TECH, each for 1 year | The site's address |
| Error tracking | Sentry: 50K errors a month, 1 year | Browser and backend errors, never user code |
| Uptime checks | Honeybadger Small account, 1 year | An alert within minutes when the site is down |
| Server metrics | Datadog Pro (10 servers, 2 years) or New Relic (free while a student) | Run times, queue wait, refusals, CPU |
| Visitor counts | Simple Analytics Starter: 100K page views a month, 1 year | Privacy-friendly usage numbers |
| Phone testing | BrowserStack Automate Mobile (1 parallel, 1 year) | The phone pass on real devices |
| Static hosting | GitHub Pages | The page, once Python runs in the browser |
| Later: accounts and storage | Clerk Pro while a student; MongoDB Atlas $50 credit | Teacher logins for live class mode; share links |
| Not for runs | Heroku: $13 a month for 24 months | Its dynos are unlikely to allow the namespaces the sandbox needs |

The offers are as listed on your pack page on Dec 3, 2026.

Release path:

1. GitHub Actions runs the full test suite on every push, then builds the Docker image and deploys it the way the server does: into one copy, then the other, then back.
2. On the server, deploy/update.sh starts the new version on the idle copy, which is the staging server. It must pass the sandbox tests inside the image, one Python and one C++ run, and checks of the page and its headers before any visitor reaches it.
3. Caddy then moves visitors to it without dropping a request (391 requests during a test switch, none failed). The old copy stops but stays, for a one-command rollback.

Monitoring: /api/metrics, behind a token, feeds Grafana or Datadog with runs by status and language, run time, queue wait, refusals by reason, cache hits and visitor checks. An uptime check calls /api/health every minute and counts a server whose sandbox stopped as down. Server errors go to Sentry without any user code; browser error reports are still to add.

## Safety and abuse

Limits used to key on the visitor's address alone. A university lab often reaches the internet through one shared address, so 40 students would have shared 2 runs at once and 60 a minute. Each browser now has its own limits (the first item below).

- [x] **Identify visitors by a signed cookie, not only by address.**

    Done (PR #23): each browser gets a signed anonymous cookie and its own limits, with a much higher ceiling per address. Now a browser gets the cookie only after an invisible Cloudflare Turnstile check, so a bot cannot mint a new one on every request.

- [ ] **Share the limits across servers.** Keep per-visitor counts in Redis, so two servers do not double each visitor's limit. Not needed while there is one server.
- [x] **Put Cloudflare in front.**

    Ready in deploy/: visitors arrive through a Cloudflare Tunnel, so the server opens no web port at all, only SSH. The visitor's address comes from Cloudflare's header, believed only from the local proxy. The rate-limit rule on /api is set in Cloudflare's dashboard at launch.

- [x] **Replace seccomp=unconfined with a tight profile.**

    Done: Docker's default list plus only what bubblewrap and gdb need, with 32-bit calls refused. Runs also cannot make namespaces of their own (bubblewrap's --disable-userns).

- [x] **Add a Content-Security-Policy header.**

    Done: scripts, styles, fonts and connections from the site itself only, plus Cloudflare's Turnstile; no framing by other sites. A browser test checks that a Python run, a C++ run and a growth estimate break none of it.

- [x] **Keep no code by default.**

    Done: one log line per run with timings and status, never code, input, output, addresses or cookies, and error reports are scrubbed the same way. Answers stay in memory for at most 24 hours; C++ build folders go after 24 hours unused.

- [x] **Run the sandbox tests on the production image** at every deploy, before traffic moves to it.

    Done: each deploy runs them inside the new copy, with a Python and a C++ run, before any visitor reaches it. CI does the same on every push.

- [x] **Patch the host automatically.**

    Ready in deploy/setup.sh: daily security updates from Ubuntu and Docker, a reboot at 03:00 UTC when a new kernel needs it, SSH with keys only, and a firewall that lets in SSH only. Its first full run is on the real server.

- [x] **Add an overload switch.**

    Done: deploy/pause.sh pauses C++, Python or both with a message for visitors, within a second and with no restart.

- [x] **Publish terms and a privacy page.**

    Done: /terms and /privacy, with the server's real limits and contact address.

## What makes it unique

Position it as the visualizer that answers questions about a run, not one that only replays it. Several advantages already exist. The first three features below are the ones that are hard to copy.

| Feature | What learners and teachers get | Effort |
| --- | --- | --- |
| Ask the recording | Click any value. "Why is it this?" jumps to the step that set it and shows the line and the values behind it. "Where was this made?" and "When does this line run next?" work the same way. It needs nothing new from the recorder and runs in the browser. | Medium |
| Compare with a working version | Load a correct solution next to yours. Both run, and the viewer stops at the first step where a variable or the output differs, side by side. | Medium to large |
| Live class mode | The teacher shares a short code and students follow on their own devices. The teacher pauses, everyone predicts the next step, and a live chart shows the answers before the reveal. | Large |
| Python offline in the browser | Instant Python with no account and no server, even in a lab with weak internet. | Large (see Faster runs) |
| Arabic and English | The whole interface and the "What this step did" text in both languages, right to left for Arabic. | Medium |
| Explain this step (optional AI) | A plain-words explanation built from the recorded state, with step numbers you can click. It runs under a daily spending cap. | Medium |

Already built, and worth leading with:

- **Long runs:** 10,000 Python steps. Python Tutor lists code that runs more than about 1,000 steps as unsupported (the paper's Table I).
- **Cost of the work:** a call tree that dashes repeated calls, and growth measured as n, n log n, n² and so on.
- **Pictures for algorithms:** index markers under array cells, grids for 2D arrays, and pointers into array cells.
- **Real C++ memory:** freed blocks, dangling pointers and leaks at the step they happen, plus AddressSanitizer and UBSan findings.
- **Predict with a score, offline session files, and a sandbox around every run.**

Share links and embeds are expected rather than unique; they come with live class mode. Check each comparison against the other tool's current site before using it in marketing.

## Cost

A pilot at one university can run for $0 on your Student Pack credit or Oracle's free tier (see Free and lowest-cost start), or for about $5–40 a month on a paid VM. Once Python runs in the browser, C++ is what drives the server bill.

| Traffic level | Runs a day (peak) | Servers | Monthly cost (approx., USD) |
| --- | --- | --- | --- |
| One university (pilot) | about 5,000 (3 runs/s) | 1 VM, 4 vCPU / 8 GB; Cloudflare, monitoring and error tracking on free tiers | 0 (Student Pack or Oracle free tier) to 40 |
| Regional | about 50,000 (20 runs/s) | 2 VMs of 4–8 vCPU for redundancy; small Redis; load balancer | 60–150 |
| Global | about 500,000 (150 runs/s) | 5–6 runner VMs of 8 vCPU at peak, scaled down off-peak, in 2–3 regions; Redis; storage for share links | 400–1,000 |

Assumptions: half the runs are C++, each using about 0.6 s of one processor, and Python runs cost no server time. The prices are approximate list prices from memory, so check them before buying. A domain adds about $10–15 a year; optional AI is extra and capped by a daily budget.

## Roadmap

There are four phases, each closed by a gate, and the public launch is Gate 2. Rough sizes for one developer working with Claude Code are 3, 3, 6 and 6 weeks, about four months in all.

Public launch comes at Gate 2, once a load test and a pilot class pass. The plan asked for 3×; on the student
subscription's largest size only 2× passed, and Gate 2 accepts 2× for the pilot (decided Dec 4, 2026).

| Phase | Work | Gate at the end |
| --- | --- | --- |
| 1. Faster core | Warm sandboxes; repeat-run cache; faster gdb start; split the bundle; speed budget in CI | **Gate 1, on to the beta:** the Targets table is met on the bench |
| 2. Public beta | VM, Cloudflare, domain; cookie limits in Redis; tight seccomp profile; monitoring, staging; terms and privacy | **Gate 2, open to everyone:** a 2× peak load test passes (3× still open) and one pilot class is done |
| 3. Signature features | Ask the recording; Python in the browser; share links, embeds; Arabic and English; unpack off the main thread | **Gate 3, scale up:** browser and server recordings match |
| 4. Classroom and scale | Live class mode; compare to a solution; cheaper C++ steps; streamed answers; optional AI explain | **Gate 4, plan done:** two or more courses use it and uptime is 99.5% for a month |

Phase 1 is done, and Gate 1 passed except the C++ step limit (see Targets). Phase 2's code is done too: the server kit in deploy/, the tight seccomp profile, Turnstile, the Content-Security-Policy, logs and metrics, the overload switch, and terms and privacy. The 3× load test (9 runs a second for a minute, half C++) passed on 4 cores: 552 runs, all ok, 95% under 0.35 s for Python and 1.30 s for C++. On the live server's largest allowed size (B4als_v2, 4 burstable vCPUs, about half that computing power) 3× failed (93.5% ok), while 2× passed (all ok, p95 0.95 s Python, 2.21 s C++). The server, domain, tunnel and monitoring are live at runsight.tech, and Gate 2 accepts the 2× result, so Gate 2 now needs only the pilot class (the server is not resized for it); Redis waits for a second server.
