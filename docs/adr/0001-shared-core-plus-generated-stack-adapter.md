# Shared core skills plus a generated stack adapter

The source harnesses were hand-built per repo, and each one copied the shared behavior (worktree discipline, proof index, handoff, review). We ship that shared behavior once, as generic runner skills in a plugin. A bootstrap skill generates only the parts that must be specific to a repo (build/test commands, state reachability, nav docs, review checks). A fix to the core then reaches every project, while each repo still gets the custom hooks the blueprints say cannot be generic.

## Considered Options

- Runners only: rejected, because stack-specific proof (simulators, dev servers, mocks) can't be expressed as config alone.
- Scaffolders only: rejected, because each generated harness drifts from the others and loses later core fixes.
