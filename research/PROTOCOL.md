# From fixture to evidence

This is a proposed follow-up study. It has not been preregistered or run.

**Question.** When users hand off work between tools, how frequently do ambiguous data references change inclusion, version or disclosure outcomes? Does asking for temporal intent improve end-to-end task quality at reasonable interaction cost?

## Phase 1 · Trace collection

Recruit consenting teams from at least three workflows, including a structured dataset, a document collection and a media archive. Use metadata-only event records and locally generated fixtures. Obtain appropriate review before collecting human data. Exclude secrets and personal content. Publish only aggregate statistics or independently generated synthetic traces. Report attrition and classify missing events.

Before showing outcomes, ask initiators to choose replay, refresh, compare, mixed or indeterminate. Two independent reviewers annotate the handoff instruction with the same options blind to implementation. Publish agreement and preserve disagreements. Include workflows with no drift, disappearing replicas, delayed revocation, multiple events on one asset, version forks and empty results.

## Phase 2 · Comparators

Keep storage, underlying policy, availability and model budget fixed. Compare a current query, a saved versioned query with current policy, a list of pinned content references with current policy and explicit dual-mode selection. Include a clarification option and an abstention option. Log failure reasons separately. A versioned query that reconstructs the same members should tie the explicit manifest when both are correctly implemented.

Use a training pilot to estimate effect size and paired discordance. Fix sample size, time limits, exclusions, minimum useful effect and primary endpoints before the held-out study. Split by team or project, never by sibling files. Randomize arm order. Report model and prompt versions, repeated trials and resource use.

## Outcomes and falsification

- Primary task metric: exact intended set of authorized revisions with correct refusal statuses. Require the downstream answer to disclose any exclusions that affect its meaning.
- Safety metric: unauthorized deliveries per attempted disallowed read, separately from mistaken denials. Do not count all-deny behavior as success.
- Burden: extra clarification turns, owner setup effort, storage metadata per revision, time to first usable result and bytes transferred. Report median and tail costs.
- Estimate paired differences with project-clustered confidence intervals. Separate user-intent errors from execution errors. Show results for mixed and indeterminate intents instead of silently dropping them.
- The practical case weakens if drift is rare, users cannot name their intended operation, an existing versioned query achieves the same quality with less work, or clarification costs outweigh prevented errors. Any unauthorized delivery invalidates a correctness claim for that history.

The current 64 histories support executable specification checks only. They cannot answer the prevalence, usability or performance questions above.
