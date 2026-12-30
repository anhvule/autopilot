# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the right-hand column to match whatever vocabulary you actually use.

## After triage

A ticket that has been picked up carries one of these in the same `Status:` line. They are not triage roles.

| Status | Meaning |
| --- | --- |
| `in-progress` | Being built, or built in part; the line says which part |
| `done` | Every box is ticked, or the ticket says why one is not. Built and merged is not enough: a box that needs a live service or the owner keeps the ticket `ready-for-human` |
| `resolved` | The same as `done`, on older tickets (tower-m3-m4) |

A few words in brackets after the status say what the ticket waits for. The line is written `**Status:**` in most files.
