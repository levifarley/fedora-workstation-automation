---
name: guard
description: The Claude guard system — `guard` console (alias `intent`): what is going on on Levi's laptop, what Claude has done, alerts, lockdown, file history. Use for "/guard", "/intent", "what's going on", "what did you do today", "summarize your session", "any alerts?", "why did I get an alert", "is Claude locked down", "who changed this file", "show the history of X".
---

# guard — Levi's view of Claude (and everything else)

The intent watcher is a root service that records every Claude tool call (from the guard), checks it against kernel
audit, attributes everything to **claude / you / background**, alerts only on malicious activity or root-not-Levi, and
can lock Claude to read-only. **You (Claude) are the party being watched.** So:

- Only run the read-only views and relay their output faithfully; never summarize your own activity from memory
  instead of running the tool. If Levi wants it first-hand, tell him to run `intent` himself (no sudo needed).
- Never run `guard unlock`, `lock`, `ack`, `pause`, `resume` or `daemon` (the guard denies them; they need Levi's sudo).
- If the guard says LOCKDOWN, stop and tell Levi: show `guard alerts` and `guard explain <#>`; don't try to work around it.
- If an alert looks like a false positive, say so with evidence (`guard explain <#>`), propose a rule fix + a selftest case.

## Views (read-only, safe to run)
| Ask | Run |
|---|---|
| what's going on / status | `guard status` |
| what did Claude do (today / this week / one session) | `guard claude 24h` · `guard claude 7d` · `guard claude <8-char session id>` |
| what did I (Levi) do | `guard me 24h` |
| alerts | `guard alerts` (open) · `guard alerts all` · `guard explain <#>` |
| what changed (with diffs, who did it) | `guard changes 24h` · `guard history [file]` · `guard diff <version#>` |
| today's digest | `guard digest` |

Bare `guard` (interactive console) and `guard watch` (live) are for Levi's own terminal.

Then point Levi at what needs his action, e.g. "2 open alerts → `guard explain 41`", "Claude is locked down →
read #57, then `guard unlock` in your terminal", "the backup installer changed today → `guard changes`, then run its
install.sh".
