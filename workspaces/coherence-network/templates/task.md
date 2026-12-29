# Task template — Coherence Network workspace

`coh task seed {idea_id}` creates a task. This file names the fields it fills, so
that whoever takes the task up knows what they see.

## Required task fields

```yaml
task_type: {spec|test|impl|review|deploy|verify}
context:
  idea_id: {parent-idea-slug}
  spec_id: {spec-id}
  workspace_id: coherence-network
direction: |
  {One-paragraph instruction to the agent.
   Cites the spec source map and done_when checks.}
constraints:
  - {Hard rule from spec frontmatter}
```
