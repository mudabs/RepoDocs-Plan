# ADR-044: The model explains the deterministic diagrams

- Status: Proposed; acceptance waits for the scored runs and the owner's review
- Date: 2026-11-29
- Issue: #128 (epic #117)
- Builds on: ADR-041 (system view), ADR-042 (domain views), ADR-043 (fact graph); keeps ADR-020/021 and ADR-028 boundaries

## Context

ADR-043 gave the discovery model the fact graph. Scored on EventShare, its edges became checkable but stayed coarse. A first attempt for #128 (`domain-facts-openai.json`) added the domain map and asked for one component per domain:
- gpt-5-mini named only 2 to 5 of the 13 API modules;
- at an 8,000-token output limit, two of three runs failed;
- every edge it drew was correct.

Models state reliable, checkable facts, but do not enumerate structure. The deterministic system and domain views already enumerate it completely.

## Decision

**A separate step, `repodocs architecture explain`.** It asks the configured provider for one or two sentences about each subject of the deterministic diagrams:
- every application;
- every data store;
- every backend feature domain.

Shared and configuration packages and external services are not subjects. Discovery is unchanged (context and prompt 1.1).

**The engine chooses the subjects** from the fact graph, using the diagram keys as ids. The model never decides what exists.

**Batches.** Subjects go out six per request.
- Each batch has a fresh, bounded context: the system-level facts, the batch's domains and their links, and up to one excerpt per subject.
- The excerpt is chosen from the subject's own directory through the usual deny, redaction and size rules. Role files (services, controllers, jobs, entry points) come first, and tests are skipped.
- A failed or incomplete batch loses only itself. A usage stop leaves the remaining batches not sent.
- Subjects the model skips are listed as not explained.

**Grounding is mechanical.**
- **`inferred`:** the statement cites an excerpt from its subject's directory (or a data store's own files).
- **`proposed`:** anything else.
- **Rejected and counted:**
  - unknown subjects;
  - duplicates;
  - empty or over-long text;
  - unknown excerpt ids.
- The model never supplies the classification, and nothing is labelled verified. Text is redacted before it is stored and escaped when rendered.

**Storage and output.**
- `.repodocs/architecture-explanations.json` holds the statements with their cited locations, batch outcomes, rejection counts and provenance, bound to the IR hash.
- `generate` renders `architecture-view-explanations.md` with a banner only while the file is current.
- A stale file, or a hand edit that changes a statement's grounding or subject, produces no page and a warning.
- The diagrams are never edited.

**Consent and limits.** The step uses the same external and source-excerpt consent as discovery and the same usage ledger and receipts (`architecture-explain`).

## Alternatives considered

- **Keep asking discovery for one component per domain.** Rejected after measurement.
- **Facts only, no excerpts.** Rejected by the owner. Statements could only restate counts and links.
- **Write the explanations into the Mermaid diagrams.** Rejected. Model text stays out of deterministic artifacts.
- **Reuse `ai-interpret` (ADR-021).** Its bundle is the whole IR, and its claims are free-form. Here the subjects are fixed, and grounding is per subject directory.

## Consequences

- Projects without a supported analyzer have no subjects, so they get no explanations.
- One excerpt per subject bounds both cost and grounding. A statement about something outside that excerpt stays `proposed`.
- The viewer does not show the explanations next to the diagram yet. The page is a generated document.
