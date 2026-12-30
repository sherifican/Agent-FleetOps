# Two critical skill patterns

This page is a part of the [README](../README.md#two-critical-skill-patterns), moved here in the same words. Only the links were adjusted.

**A report is not an artifact** (from the dispatch/verification skills — both directions):

![A report is not an artifact: when a delegated leg finishes, the artifact is read whatever the report says. Success with a confirming artifact is trusted. Success with an absent or wrong artifact means the report lied: flag the leg, keep the evidence. Failure with work that landed is a false failure: keep it, correct the routing record. Failure with nothing there is a real failure: now retry.](anim/report-is-not-an-artifact.gif)

<details><summary>diagram source (mermaid)</summary>

```mermaid
flowchart LR
    L[delegated leg finishes] --> R{"report says?"}
    R -->|"success, rc=0"| A1["read the ARTIFACT <br/>bytes, hashes, content"]
    R -->|"failure / error"| A2["read the ARTIFACT anyway <br/>false failures cost a full redo"]
    A1 -->|artifact confirms| OK([trust])
    A1 -->|artifact absent or wrong| BAD(["the report lied - flag the leg, keep the evidence"])
    A2 -->|work actually landed| SAVE(["false failure - keep it, <br/>correct the routing record"])
    A2 -->|nothing there| RETRY(["real failure - now retry"])
```

</details>

### Why the routing table looks like that

Routine bounded labor is local-first; decompose before escalation; choose the cheapest capable role;
use cloud as support; apply token thrift to metered cloud work, not free local generation; and gate
effort bumps with evidence. The canonical procedures remain [`model-routing-table`](../skills/model-routing-table/SKILL.md)
and [`fleet-model-routing`](../skills/fleet-model-routing/SKILL.md); use the [routing decision record](../templates/routing-decision-record.md.template) to record a local choice.

| Posture | Route | Stop paying for |
|---|---|---|
| One subscription, no GPU | Standing-effort subscription; draft/review as roles | unattended high-effort loops and spare APIs |
| +1 16 GB GPU | Local routine work; cloud review or hard/long work | paid boilerplate generation |
| +2nd cloud subscription | Use only for independent or capacity-bound work | duplicate default labor |
| Two boxes | Local labor on both; cloud support/escalation | cloud orchestration plus routine cloud legwork |

**If you only take one thing:** record why a route earned escalation and what evidence would change it.

**Audit the test before trusting it** (from `skills/eval-integrity`):

![Audit the test before trusting it: an eval says PASS. Four scenes show where the audit can stop, ending with the case that earns trust. Could ground truth leak into input or scoring? If yes, the result counts as inflated: fix the leak first. If no, has the check been seen failing on a known-bad case, beside a clean control? If not, the check is decoration, not evidence. If yes, were the raw inputs and outputs eyeballed? If not, the PASS is still a claim: look at the raw data first. Trust the result only after all three.](anim/audit-the-test.gif)

<details><summary>diagram source (mermaid)</summary>

```mermaid
flowchart TD
    E[an eval says PASS] --> Q1{"could ground truth <br/>leak into input or scoring?"}
    Q1 -->|yes| INF["INFLATED - fix the leak first"]
    Q1 -->|no| Q2{"has the CHECK been seen failing? <br/>known-bad case - clean control"}
    Q2 -->|no| DEC["a check nobody watched fail <br/>is decoration, not evidence"]
    Q2 -->|yes| Q3{"eyeballed raw inputs <br/>and outputs?"}
    Q3 -->|yes| T([trust the result])
    Q3 -->|no| NC["still a claim <br/>look at the raw data first"]
    style DEC fill:#3a1a1a,stroke:#e63946,color:#ffffff
    style INF fill:#3a1a1a,stroke:#e63946,color:#ffffff
```

</details>
