# ADR-041: Fact-based system view

- Status: Accepted
- Date: 2026-11-29
- Issue: #118 (epic #117)

## Context

The #77 walkthrough found the deterministic overview and the AI architecture views shallow. Only the ERD was useful.

The deterministic overview collapses each application into one summary box. Yet the System IR already records, with evidence:
- applications (services);
- databases, and entity-to-table mappings;
- the dependencies each manifest declares and each module imports;
- configuration keys.

For EventShare at `93970207` that includes:
- a separate Worker application;
- configuration for Cloudflare R2, Stripe, Clerk and RabbitMQ;
- the Clerk SDK imported by the web app.

## Decision

Generate `system.mmd`, a deterministic diagram of applications, data stores and external services, drawn only from System IR facts.

- **Applications** are service nodes, labelled with framework and toolchain (Next.js, Expo), root directory and counts. Unresolved HTTP request sites are reported on the application; they are not drawn as edges.
- **Data stores** are database nodes, linked to an application by:
  - its datasource configuration keys (observed, solid edge); or
  - entity-to-table mappings in the application (inferred, dashed when that is the only basis).
- **External services** come from a small, reviewed catalog in `repodocs.system_view.CATALOG`, matched in three ways:
  - **dependency names:** exact names or explicit prefixes of production SDKs, so test libraries never match;
  - **modules' imports** of those dependencies (observed, solid);
  - **configuration-key tokens** (observed, solid).

  A declared dependency alone gives a dashed edge. A vendor is named only when a dependency or a configuration token names it: R2 keys make S3-compatible storage "Cloudflare R2".
- Ownership is by location: a manifest, configuration file or module belongs to the application whose root directory holds it.
- **Evidence:** every node and edge carries `%% evidence` comments with file and line references, plus a `%% basis` comment listing the kinds of evidence behind the edge. The viewer shows these.
- `system.mmd` is an optional deterministic artifact: generated only when an application or data store exists, owned through the manifest like `erd.mmd`, and retired cleanly when its input disappears. The viewer opens it first unless an AI architecture view exists.

## Alternatives considered

- **Infer services from file and directory names.** Rejected: names are not evidence.
- **Let a model draw the system view.** Deferred to #122, where the model explains this fact graph rather than replacing it.
- **Treat every declared dependency as a solid use.** Rejected: declarations without imports or configuration are weaker evidence and are drawn dashed.

## Consequences

- Projects with supported stacks get a useful first diagram without any model. Projects without a supported analyzer get no system view rather than a misleading one.
- The catalog must be extended deliberately. Unknown services are not shown.
- Known limitation: the scanner keeps one manifest per dependency name within a repository, so a dependency declared by two applications is attributed to one of them. Configuration and import evidence still link the other.
- Golden fixtures count one more diagram per case.
