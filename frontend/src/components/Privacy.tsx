import { useEffect, useState } from 'react';

// Public deployments only: what the server keeps, what it does not, and the rules of use. The facts that differ
// per deployment (who runs it, contact, how long the run log is kept, limits) come from GET /api/about.
type About = { operator: string; contact: string; run_log_days: number; error_reporting: boolean; sandbox: boolean; cache_minutes: number;
  limits: { runs_per_minute: number; runs_per_day: number; time_limit_seconds: number; source_bytes: number } };

export function Privacy({ onClose }: { onClose: () => void }) {
  const [about, setAbout] = useState<About | null>(null), [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    fetch('/api/about').then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((a: About) => { if (live) setAbout(a); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);
  const who = about?.operator || 'the people running this server';
  return <section className="panel privacy" role="dialog" aria-label="Privacy and terms" data-testid="privacy">
    <div className="run-head"><h2>Privacy and terms</h2><button type="button" onClick={onClose}>Close</button></div>
    {failed && <p className="hint">Could not load this server&apos;s details. The general rules below still apply.</p>}
    <h3>What happens to your code</h3>
    <ul>
      <li>When you press Run, your code and program input are sent to this server, run once in an isolated sandbox {about?.sandbox === false ? '' : '(no network, no access to other files) '}and the recording is sent back to you. C++ programs run a second time for the memory check.</li>
      <li>Your code is <b>not saved</b> to the server&apos;s disk or database. You keep the recording in your browser, and can save or export it yourself.</li>
      {about?.cache_minutes !== 0 && <li>So that running the same program again is instant, a recording may stay in the server&apos;s memory for up to {about ? `${about.cache_minutes} minutes` : 'a short time'}. Memory is cleared when the server restarts. Programs that use randomness or the clock are never kept.</li>}
    </ul>
    <h3>What the server keeps</h3>
    <ul>
      <li>Your account: a number, the invite it came from and when you joined. No name, email or password.</li>
      <li>A sign-in cookie (needed to run code), valid for 30 days or until you sign out.</li>
      <li>A run log: for each run, when, the language, how it ended and how long it took{about ? `, deleted after ${about.run_log_days} days` : ''}. It is used for the limits below and to spot abuse.</li>
      <li>Your network address is used in memory for rate limits and is not written to the database or the server&apos;s logs.</li>
      {about?.error_reporting && <li>When the server itself fails, a technical error report (stack trace and request id, without your code) is sent to the operator&apos;s error tracker.</li>}
    </ul>
    <h3>Rules of use</h3>
    <ul>
      <li>Run programs for learning and teaching. Do not try to break out of the sandbox, attack other systems, mine, or overload the service.</li>
      <li>Limits{about ? `: ${about.limits.runs_per_minute} runs per minute and ${about.limits.runs_per_day} per day per account, up to ${about.limits.time_limit_seconds} s and ${(about.limits.source_bytes / 1024).toFixed(0)} KiB of code per run` : ' apply per minute and per day'}.</li>
      <li>Accounts that break these rules can be disabled. The service is provided as is, may change or be reset, and comes with no guarantee.</li>
    </ul>
    <p className="hint">Run by {who}.{about?.contact ? <> Contact: <span data-testid="privacy-contact">{about.contact}</span>.</> : ''} Ask them to delete your account and its run log at any time.</p>
  </section>;
}
