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

- **Applications** are service nodes, labelled with framework and toolchain (Next.js, Expo), root directory and counts. HTTP request sites that match no endpoint are counted on the application, not drawn.
- **HTTP calls (#121).** A request site whose method and path match an endpoint of another application in the same project links the two applications.
  - A literal path gives a solid edge. A template path matches only by pattern, so on its own it gives a dashed edge.
  - The label counts both kinds, for example "HTTP: 20 literal, 25 by pattern". The basis comment notes when the base URL is only the default of an environment variable.
  - A method of `ANY` never matches.
  - Only endpoints in the same repository are matched. A call into another repository stays an ADR-018 candidate until confirmed. A literal path that fits endpoints of two applications is drawn only as a pattern.
  - Whole-segment placeholders such as `{id}` or `{encodeURIComponent(id)}` are compared alike.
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

## Amendment (2026-11-29, #121)

The React adapter now follows one kind of request helper. A helper is a function whose body calls ``fetch(`${BASE}${path}`)``, where:
- `path` is its own first parameter;
- `BASE` is a constant with a literal value, or the literal default of `process.env.X || '...'` (or `?? '...'`);
- the constant is in the same module or one import away.

Each call of the helper, in its module or in a module that imports it by name, becomes an `http_request` site:
- **Path:** the call's first argument, kept as literal or template text. A query string is dropped. A variable path is reported as a `dynamic-routing` limitation.
- **Method:** a literal `method` in the helper's own fetch options wins. Otherwise, when the helper takes options, the caller's literal `method` option counts, and with no options the method is `GET`. An options variable, a spread or a non-literal method gives `ANY`.
- **Evidence:** the call line, the helper's fetch line and the base declaration.

The site's `helper` and `base_url_environment_default` attributes record how it was found. Nothing is executed or substituted.

Limitations:
- Calls attach to the module that calls the helper, often `lib/api.ts`, not to the page that uses its wrapper.
- An environment variable can point the base elsewhere at runtime.
- These are matches of declared code, not observed traffic.
