# Shared core skills plus a generated stack adapter

The source harnesses were hand-built per repo, and each one copied the shared behavior (worktree discipline, proof index, handoff, review). We ship that shared behavior once, as generic runner skills in a plugin. A bootstrap skill generates only the parts that must be specific to a repo (build/test commands, state reachability, nav docs, review checks). A fix to the core then reaches every project, while each repo still gets the custom hooks the blueprints say cannot be generic.

## Considered Options

- Runners only: rejected, because stack-specific proof (simulators, dev servers, mocks) can't be expressed as config alone.
- Scaffolders only: rejected, because each generated harness drifts from the others and loses later core fixes.

## The seam in code

Added 2026-12-27 (gate integrity ticket 21).

- **One protocol.** `adapters/protocol.py` names every hook once, with what the core does when an adapter leaves it out. An adapter module ends with `ADAPTER = Adapter(…)`. A hook name the protocol does not have fails as the adapter loads, so a typing mistake cannot switch a gate off.
- **One registry.** `adapters.REGISTRY` maps the name in `[adapter] name` to a module. Nothing else imports an adapter by name.
- **Adding an adapter** takes its module in `adapters/` and one line in the registry.
- **A repo cannot add one.** Its config can only pick a registered name. The guard loads these modules, so a path in the config would let a run put its own code inside the guard. A file dropped into the folder is not an adapter until someone lists it.
- **Some hooks hold in every repo**, whichever adapter it uses: the placeholders, the excluded paths, the script-owned keys and the secret values. A command written for another stack is then refused, not run with `{port}` in it.
- **The guard's rules for one stack are in its adapter**, as `Adapter.guard`. The guard asks every adapter about every call, and a rule says itself where it holds. The Tap guard holds in any repo with `moves_value = true`, an API or generic one included. The rule against `harness api` on a remote server holds in any investigate run. Shell taps are refused in an iOS run only.
- **An adapter names its gate files** in `gate_files`, each with what writes it. The guard keeps every adapter's in every harness repo. It asks about them last, so naming one never changes which refusal another call gets.
- **Every adapter is loaded by the guard and by the session-end hook.** One that cannot load stops both in a repo of any stack (ADR 0004). An adapter therefore imports a slow library, such as the network one, where it uses it.
