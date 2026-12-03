# Next steps

Dec 3, 2026. This is everything left before the public launch, in order. Steps 4 to 8 are explained in more detail in
[deploy/README.md](../deploy/README.md), and [LAUNCH_PLAN.md](LAUNCH_PLAN.md) explains why each step is needed. Tick
each box as you finish it.

## 1. Merge the open work

- [ ] Merge PR #26 once its checks pass, either by saying "merge" to Claude or on GitHub. PR #26 contains Gate 1,
  Phase 2's safety work, the deploy kit, the paper update and this file.

## 2. Claim the free offers

From the GitHub Student Developer Pack:

- [ ] **Azure for Students:** $100 of credit with no card, for students aged 18 and over. Check the remaining credit
  in the Azure portal each month. At about $8 a month it lasts a year.
- [ ] **A domain, free for a year:** from Name.com (.dev, .app, .live and others), Namecheap (.me) or .TECH.
- [ ] **Honeybadger** for uptime checks, and **Sentry** for error reports. Grafana Cloud's free plan or Datadog Pro for
  metrics is optional.

Also:

- [ ] Open a **Cloudflare** account on the free plan.

## 3. Put the domain on Cloudflare

Start this early, because the nameserver change can take up to a day.

- [ ] Add the domain to Cloudflare on the free plan.
- [ ] At the registrar, replace the nameservers with the two that Cloudflare shows.
- [ ] Wait until Cloudflare lists the domain as *Active*.
- [ ] Under the domain's **SSL/TLS** settings, turn on *Always Use HTTPS*.

## 4. Create the server

- [ ] If you have no SSH key on your computer, make one with `ssh-keygen -t ed25519`.
- [ ] In the Azure portal, go to **Virtual machines**, then **Create**. Choose:
  - image *Ubuntu Server 24.04 LTS (x64)*
  - the nearest region the subscription allows (Europe or the UAE)
  - authentication *SSH public key*, pasting `~/.ssh/id_ed25519.pub`
  - inbound port *SSH (22)* only
- [ ] For the size, take 2 vCPUs and 4 GB for the pilot. In the load test, 2 cores handled 1.5× the pilot's peak.
  - If the subscription includes free burstable VM hours, a 1 GB size can serve the pilot with the 4 GB swap file that
    `setup.sh` makes, but each build is much slower.
  - Burstable sizes slow down once their CPU credit runs out.
- [ ] Sign in with `ssh azureuser@<the server's address>`.

## 5. Set up the server

```sh
sudo git clone https://github.com/abdelrahman-ah1/code-visualizer.git /opt/codeviz
sudo /opt/codeviz/deploy/setup.sh
```

- [ ] If the repository is private, clone it with a read-only deploy key instead (deploy/README.md, step 2).
- [ ] If `setup.sh` says an update needs a reboot, run `sudo reboot`, then sign in again.
- [ ] Check the result:
  - `sysctl kernel.apparmor_restrict_unprivileged_userns` prints `0`.
  - `sudo ufw status` lists SSH only.
  - A new terminal can still sign in with your key.

## 6. Connect the Cloudflare Tunnel

- [ ] In Cloudflare **Zero Trust**, go to **Networks**, then **Tunnels**, then **Create a tunnel**, and choose type
  *Cloudflared*. Give it a name, choose the *Docker* environment, and copy the token (the long string after `--token`).
- [ ] Put the token on the server: run `sudo nano /etc/codeviz/tunnel.env` and write `TUNNEL_TOKEN=<the token>`.
- [ ] In the tunnel's settings, add a public hostname (route) for the domain: service type *HTTP*, URL `caddy:8080`.

## 7. Turn on the visitor check, and fill in the settings

- [ ] In Cloudflare, go to **Turnstile**, then **Add widget**. Enter the domain as the hostname and choose widget mode
  *Managed*. Copy the site key and the secret key.
- [ ] Run `sudo nano /etc/codeviz/app.env` and fill in:
  - `CODEVIZ_CONTACT`: an address where visitors can reach you. The terms and privacy pages show it.
  - `CODEVIZ_TURNSTILE_SITE_KEY` and `CODEVIZ_TURNSTILE_SECRET`: the two keys from the previous step.
  - `CODEVIZ_METRICS_TOKEN`: make one with `openssl rand -hex 24`. Step 10 uses it.
  - `CODEVIZ_SENTRY_DSN`: the DSN of a new Sentry project (platform Python, FastAPI). Step 10 uses it.
- [ ] Leave `CODEVIZ_SECRET` as `setup.sh` made it. If it changes, every visitor has to pass the check again.

## 8. Deploy and check the site

```sh
sudo /opt/codeviz/deploy/update.sh
```

- [ ] Wait for the first build: 5–15 minutes on a small server. It ends with `Done: ... serves visitors from the blue
  copy`.
- [ ] Run `sudo /opt/codeviz/deploy/update.sh --status`. It should show the blue copy serving, and the check through
  Caddy should pass.
- [ ] Open `https://<your domain>` and run a Python example and a C++ example. Then open `/terms` and `/privacy` and
  check that they show your contact address.
- [ ] Optionally, check from your own computer:
  `python3 deploy/smoke.py https://<your domain> --https`.
  Every check should pass, and it notes that runs need the visitor check.

## 9. Add the Cloudflare rate limit

- [ ] In the domain's security rules, add one rate limiting rule (the free plan allows one):
  - Match: URI path starts with `/api/`.
  - Limit: more than 200 requests in 10 seconds from one IP address.
  - Action: *Block*.

  This sits above the server's own limits (600 runs a minute per address), so it only stops floods. A whole class
  behind one campus address stays under it.

## 10. Monitoring

- [ ] **Uptime:** in Honeybadger, add an uptime check:
  - URL: `https://<your domain>/api/health`, every minute.
  - Expect status 200 and the body text `"active":true`, so that a server whose sandbox stopped counts as down.
  - Send alerts to your e-mail or phone.
- [ ] **Errors:** with `CODEVIZ_SENTRY_DSN` filled in, run `sudo /opt/codeviz/deploy/update.sh --settings`.
- [ ] **Metrics** (optional): point Grafana Cloud's or Datadog's Prometheus scraper at
  `https://<your domain>/api/metrics`, with the header `Authorization: Bearer <CODEVIZ_METRICS_TOKEN>`. Add an alert
  for when "busy" refusals keep rising or queue wait stays above a few seconds.

## 11. Gate 2, part 1: the 3× load test

Gate 2 needs 9 runs a second for a minute, half of them C++, with at least 99% of runs ok and 95% of runs under 1 s
for Python and under 3 s for C++. That passed on 4 cores, so resize the server to 4 non-burstable vCPUs for this test
(Azure: stop the VM, change its size, start it). Run the test before the pilot or at a quiet time, because the test
copy shares the server with the live one.

The live site needs the visitor check for every run, so the test runs against a separate copy without the Turnstile
keys. That copy is reachable only from the server itself:

```sh
cd /opt/codeviz
IMAGE=$(sudo sh -c 'cat /var/lib/codeviz/state/$(cat /var/lib/codeviz/state/active).image')
sudo docker run -d --rm --name codeviz-loadtest -p 127.0.0.1:8090:8000 \
  --read-only --tmpfs /tmp:size=2g,exec --cap-drop ALL --memory 3g --pids-limit 512 \
  --security-opt seccomp=deploy/seccomp.json --security-opt apparmor=unconfined \
  --security-opt systempaths=unconfined --security-opt no-new-privileges:true "$IMAGE"
sleep 20
python3 -m backend.load_test http://127.0.0.1:8090 --json ~/loadtest.json
sudo docker rm -f codeviz-loadtest
```

- [ ] The test ends with `PASS`. Keep `~/loadtest.json` and the printed table for the Gate 2 record.
- [ ] To confirm the 2-core pilot size instead, run the same test with `--rate 4.5` (1.5×). This passed in testing.
- [ ] Resize the server back afterwards if the larger size costs more credit.

## 12. Gate 2, part 2: the pilot class

- [ ] Choose one course section and agree on a date with the instructor.
- [ ] Before the class:
  - Deploy the latest version (`sudo deploy/update.sh --pull`).
  - Check that the uptime alert works.
  - Keep `sudo deploy/pause.sh cpp` ready in case the server becomes overloaded.
- [ ] During the class, watch the metrics or the log: `sudo docker logs --tail 50 codeviz-blue-1`, or `green` if the
  green copy is serving.
- [ ] Afterwards:
  - Collect short feedback from the students and the instructor.
  - Note the uptime, the error reports and any "busy" refusals.
- [ ] Gate 2 passes when the load test has passed and the pilot class is done. Then open the site to everyone.

## 13. Routine work after launch

| When | What |
| --- | --- |
| To deploy new code | `cd /opt/codeviz && sudo deploy/update.sh --pull` |
| If a deploy goes wrong | `sudo deploy/update.sh --rollback` (about a minute) |
| After editing `/etc/codeviz/app.env` | `sudo deploy/update.sh --settings` |
| Under heavy load | `sudo deploy/pause.sh cpp` (or `python`, `all`, with a message in quotes); `sudo deploy/pause.sh off` resumes |
| Once a month | `sudo deploy/update.sh --fresh` (rebuilds with the newest Ubuntu packages); check the Azure credit |
| Now and then | `sudo deploy/update.sh --status`; `/var/log/unattended-upgrades` (security updates install by themselves) |
| Before the free year ends | Renew the domain, or move it |
| When the Azure credit ends | Move to Oracle's free Arm server (after the C++ recorder supports Arm; sign-up needs a card) or a €5–6 VM |

## 14. The paper

- [ ] Replace the placeholder authors, faculty and e-mail addresses in `paper/main.tex` (the TODO near the top).
- [ ] After the pilot class, add what it showed. The paper measures correctness and speed, not learning, and says so.
- [ ] To rebuild the PDF: `cd paper && latexmk -pdf main.tex`.

## 15. Later: Phases 3 and 4

These steps are code work that Claude can do when you ask. The launch plan has the details.

- **Phase 3, signature features:**
  - Ask the recording: "Why does this variable hold 7?" in one click.
  - Python in the browser on Pyodide.
  - Share links and embeds.
  - Arabic and English.
  - Opening a 10,000-step recording without freezing the page, in under 80 MB.

  Gate 3 passes when browser and server recordings match.
- **Phase 4, classroom and scale:**
  - Live class mode.
  - Comparing a run with a working solution.
  - Cheaper C++ steps: 5,000 C++ steps in under 5 s, the one target Gate 1 missed.
  - Streamed answers.
  - An optional AI explanation of each step.

  Gate 4 passes when two or more courses use the site and uptime is 99.5% for a month.
- **Before a second server:**
  - Move the per-visitor limits and the repeat-run cache to Redis.
  - Give both servers the same `CODEVIZ_SECRET`.
- **Also later:**
  - Error reports from the browser.
  - A custom AppArmor profile for the app containers.
  - Building the image in GitHub Actions and pushing it to a registry, so a small server only pulls it
    (`update.sh --image`).
