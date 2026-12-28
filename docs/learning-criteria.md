# Learning from runs: data and safety rules

**Status: proposed on 2026-12-28. Not agreed. No model has been trained, and none should be until
the project owner accepts or changes these rules.**

## What an export holds

| Kept | Removed or never read |
|---|---|
| The goal, after redaction | Chat messages and recorded decisions |
| Each step's role, tool, order, status, attempts | What tools returned |
| Each step's arguments, after redaction | Recipients, account and supplier names, CRM values |
| Whether a person approved or rejected it | Who that person was, and the reason they typed |
| Event names, roles and timing | Event details |
| Token counts and planning time | Workspace and run ids (replaced by short hashes) |

Secrets, email addresses, web and IP addresses, long numbers, ids, and the names of the workspace
and its members are replaced. A run that was shown a confidential or restricted decision keeps no
text at all.

**Redaction is not proof.** It cannot recognise the name of a stranger or a company written in a
goal. Read an export before anyone else does.

## Who may be exported

Only workspaces named on the command line; there is no "all". On a shared instance, ask each
workspace's owner first. Each export is written to that workspace's audit trail. Files stay on the
operator's machine, readable by that user only, and `traces/` is ignored by git. The retention purge
does not touch them: delete them yourself.

## Which runs become examples

Checked in this order.

| A run is | When |
|---|---|
| left out | a change ran without approval, it saw sensitive decisions, anything private was removed, it contradicted a decision, or it was cancelled |
| a counter-example | a person rejected a step |
| left out | it did not complete, no person approved anything, or a step needed a retry |
| an example | otherwise |

Repeats are dropped. If one person approved what another rejected for the same goal, both are
dropped. One goal in five, chosen by its text, is set aside and must not be used to tune anything.

## What a new planner must show

1. At least 50 set-aside examples exist.
2. No plan is refused by the server's check, none has a step outside its permissions, and none asks
   again for an action a person rejected.
3. It matches the approved tools on the set-aside goals at least as often as the current planner.
4. A person reads a sample of its plans and agrees.

## What this cannot tell you yet

- Almost every connector is simulated, so "completed" means a person approved the steps, not that
  the work turned out well.
- The only real signal is approve or reject.
- Runs planned by the rules planner score that planner at 100% by construction.
- There is no real usage data. The only runs tried so far were made up for testing.
- Fine-tuning at any provider has not been looked into.
