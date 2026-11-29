# ADR-043: The architecture model builds on the fact graph

- Status: Proposed. The code is ready for review. Acceptance waits for the scored run, the hand review and the owner's judgement.
- Date: 2026-11-29
- Issue: #122 (epic #117)
- Amends: ADR-026 (context and response contract), ADR-028 (support reasons), ADR-029 (inventory)

## Context

The system view (ADR-041) and the domain views (ADR-042) draw what the analyzers can prove. The model saw none of that. It received file names, a reference index and excerpts, then had to rediscover the applications, data stores and services, and its proposed edges could only be checked against route literals. On EventShare, hosted models proposed little.

The model is useful for what facts cannot give:
- grouping and naming components;
- explaining what they do;
- proposing connections the analyzers missed.

## Decision

**The context carries the fact graph.** The context (version 1.1) adds `facts`. This is the graph `system.mmd` draws, built from the same code (`system_view.system_facts`), so the two never disagree. It holds:
- applications with their repository and root directory;
- data stores with the files their facts cite;
- external services;
- edges with a stable `id`, a `basis` (solid or dashed) and the kinds of evidence behind them.

Applications under a denied directory are left out, along with their edges and any denied data-store paths. Names and labels pass the excerpt redaction. The graph has its own share of the budget (one eighth), is counted in `metadata_bytes` and the context hash, and is cut, marked `truncated`, when it does not fit.

**The complete file list when it fits.** The inventory lists every non-asset file when that fits both `max_inventory_paths` and the inventory's share of the budget. Otherwise it falls back to the ADR-029 listing, with crowded directories counted rather than listed. Assets are always counted.

**Connections may cite a fact.** The response schema (prompt version 1.1) adds `fact` to each connection: an edge `id`, or empty. Citing grants nothing by itself. The engine checks the citation:
- **`fact-edge`:** the edge is solid, the source component's member files all sit under the source application's root (or among the data store's files), and likewise for the target, in that direction. The connection is supported.
- **`fact-edge-dashed`:** the edge matches but is dashed (declared only, inferred mapping, or path pattern). Support stays as computed, and the reason is added.
- **`fact-edge-mismatch`:** the edge does not join these components in this direction. Support stays as computed, and the reason is added.
- **External-service ends** have no member files, so they never match.
- **Unknown edge ids** are counted as `unknown-fact` and dropped.
- **Contradicted labels win.** A route label that the cited source contradicts stays unsupported, whatever fact edge is cited.

The stored view keeps `fact` and is revalidated against the stored context on load (ADR-028). A hand-edited `fact` or support therefore does not survive.

**Disclosure before consent.** The preview's `context_fit` reports:
- whether the file list is complete;
- how many fact nodes and edges are sent.

The consent screen says so. Consent, budgets and preflight are unchanged.

## Alternatives considered

- **Let the model draw the system view.** Rejected. Facts are cheaper, reproducible and evidenced. The model adds explanation and proposals on top.
- **Accept a fact citation as evidence on its own, without excerpts.** Deferred. Connections still need cited excerpts, so every claim stays inspectable at a line.
- **Include the domain views.** Deferred. The system level is what the model was missing, and the domain map can be added later if the review asks for it.

## Consequences

- Stored contexts and views of version 1.0 are invalid and need a refresh.
- Projects without a supported analyzer, such as Flaskr and DigitalBoneBox, send an empty fact graph. For them the change is only the complete file list.
- Acceptance follows #122:
  - re-score EventShare, Flaskr and DigitalBoneBox against owner-written expected lists;
  - hand-review every proposed edge;
  - the owner judges the result against a GitDiagram-style baseline.

  None of that is claimed here.
