# Dashboard models

`DashboardParity.tla` models six bounded feature groups: pages, charts, explorer, canaries, FAULTLINE and wording. Acceptance requires both feature sets to be complete and sanitised; benchmarking requires accepted parity. It was checked before this task's implementation. The feature flags abstract actual content. Only the structural comparator, behavioral tests and real browser runs establish parity of emitted artifacts.

`BuildCanaries.tla` and `Publication.tla` are unchanged source models ported from the reviewed Go prototype. They describe freshness/count overrides, red alerts, sanitisation before emission, transcript exclusion, selected/rendered session sets and bounded point sets. They do not prove detector accuracy, SQL correctness, pixel layout, or optional Presidio availability.

```mermaid
flowchart LR
  Go[Go pages and controls] --> Compare[Compare emitted artifacts]
  Python[Python pages and controls] --> Compare
  Compare --> Browser[Exercise both sites in Chrome]
  Browser --> Bench[Alternate five builds per generator]
```

This view hides individual feature flags, failure branches and terminal stuttering. It is not checker output.

Run installed TLC with a new evidence directory. No downloads are required or performed:

```sh
mkdir -p .scratch/parity-model
cp spec/DashboardParity.tla spec/DashboardParity.cfg .scratch/parity-model/
node /path/to/statechart-pi/scripts/run-tlc.mjs --check
node /path/to/statechart-pi/scripts/run-tlc.mjs \
  --spec .scratch/parity-model/DashboardParity.tla \
  --config .scratch/parity-model/DashboardParity.cfg \
  --out .scratch/parity-model/check-01 --timeout-seconds 60
```

The pinned workflow `GoParityV2` remains separate. It constrains ordering and forbids merge, but does not prove product behavior. Raw task-local TLC output, assumptions and exact commands are preserved in the delivery's `model-evidence/` directory, not in public source control.
