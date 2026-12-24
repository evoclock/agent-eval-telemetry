# Bounded build-canary model

`BuildCanaries.tla` checks build ordering over all 32 combinations of five Boolean inputs: stale data, a count drop, a stale override, contamination, and sentinel drift.

The model requires sanitisation before emission. It rejects freshness or count failure without an override. An override cannot conceal an alert. Fairness requires a run to reach a rejected or completed terminal state.

```mermaid
flowchart LR
  Loaded[Read source snapshot] --> Checked[Check the four canaries]
  Checked -->|pipeline failure without override| Rejected[Reject before output]
  Checked -->|accepted or explicit override| Safe[Sanitise display data]
  Safe --> Output[Emit pages and manifest]
```

The diagram is a reader-facing view, not the checker output. It hides terminal stuttering and the combinations of failure flags. Sanitiser failure is represented by not reaching the safe state; the Go implementation returns an error.

The prebuild check used installed TLC 2.19, one worker, with no downloads:

```sh
tlc -workers 1 -metadir "$EVIDENCE/states" \
  -config .scratch/go-proto-model/BuildCanaries.cfg \
  .scratch/go-proto-model/BuildCanaries.tla > "$EVIDENCE/tlc.out" 2>&1
```

The checked scratch sources are preserved here unchanged. With a fresh metadata directory, the equivalent source-checkout command is:

```sh
tlc -workers 1 -metadir "$EVIDENCE/states" \
  -config go/spec/BuildCanaries.cfg go/spec/BuildCanaries.tla
```

The observed prebuild result was `Model checking completed. No error has been found.`, with 136 generated states, 104 distinct states, and depth 4. Raw results remain in the local delivery evidence, not in public source control. An initial model run exposed missing parentheses in the next-state red-banner assignment. The assignment was corrected without weakening the invariant before implementation.

This model abstracts threshold calculations and detector correctness into Boolean inputs. It does not prove regex coverage, SQLite snapshot semantics, numeric validation, file-write atomicity, route parity, or browser rendering. Go tests cover those behaviours where specified; the Chrome verifier checks the generated charts separately. The supplied `GoProto` lifecycle model remains separate and covers draft-only delivery without merge.

## Publication and interactive slices

`Publication.tla` was checked before the parity implementation. It models two representative session IDs, transcript inclusion on/off, sanitization before emission, slice changes, and a bounded point set. Its invariants require sanitized published text, no messages in transcript-excluded output, one consistent selected/rendered session set, and a bounded swarm. Two IDs represent set membership, not the production point cap of 150. Runtime tests separately check that cap and pairwise non-overlap.

```mermaid
flowchart LR
  Read[Read source snapshot] --> Safe[Sanitize all dynamic text]
  Safe --> Packed[Pack a bounded session sample]
  Packed --> Emit[Emit pages and safe JSON]
  Emit --> Slice[Apply one selected session set]
  Slice --> Emit
```

This view hides stuttering and Boolean/set combinations. It is not a code proof. The model does not describe regex detection accuracy, DOM APIs, layout pixels, or Presidio availability.

Recheck with installed TLC and a fresh local metadata directory:

```sh
tlc -workers 1 -metadir "$EVIDENCE/publication-states" \
  -config go/spec/Publication.cfg go/spec/Publication.tla
```

The raw prebuild `checked-no-errors` output and exact adapter arguments are retained in the task's local parity evidence. The separately supplied `GoParity` model was also rechecked and constrains draft-only delivery without merge.
