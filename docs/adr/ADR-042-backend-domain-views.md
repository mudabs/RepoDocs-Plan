# ADR-042: Backend domain views

- Status: Accepted
- Date: 2026-11-29
- Issue: #119 (epic #117)

## Context

The system view (ADR-041) shows applications and what they use, but not what is inside a backend. The System IR already holds the inside of a Spring Boot service:
- class stereotypes (controller, service, component, repository, entity, configuration) and packages;
- endpoints exposed by controllers;
- constructor and field dependencies between classes;
- repository-to-entity links, and entity-to-table mappings.

For EventShare at `93970207` that is 18 packages in the API and 6 in the Worker.

## Decision

- **Domains.** Classes of each Spring Boot service are grouped by the first package segment below the service's base package. `com.eventshare.api.media` is the `media` domain.
- **`domains.mmd`, the map.** One box per domain with its controller, service, repository, endpoint and table counts.
  - Shared and configuration packages (root, common, config, and similar) are grouped apart.
  - Only links between feature domains with two or more constructor or field dependencies are drawn. Every link, including weaker ones and links to shared packages, is still cited in `%% evidence` comments.
- **`domain-<service>-<domain>.mmd`, the detail views.** Layers from controllers to services, components and repositories to tables.
  - Dependencies on other domains collapse into one stub per domain, naming the classes used.
  - Dependencies on shared packages are listed in a comment, not drawn.
  - Repository-to-table edges go through the repository's entity and its table mapping. That mapping is inferred (by JPA table name), so those edges are dashed.
- **Artifacts.** These are optional deterministic artifacts, recognized by name, owned through the manifest, and retired when their input disappears.
- **Viewer.** It lists the map as "Backend domains" and offers the detail views in one dropdown rather than one tab each.

## Alternatives considered

- **Draw every dependency on the map.** Rejected: EventShare's map became unreadable, a tangle of crossing edges. The threshold applies to drawing only; nothing is dropped from the evidence.
- **One detail diagram per class or per endpoint.** Rejected: too many files, and too little structure in each.
- **Group by naming conventions or directory guesses.** Rejected: the package is a fact, conventions are not.

## Consequences

- Spring Boot projects get component-level diagrams without a model. Other stacks get none until an analyzer supports them.
- A project with many domains produces many files. The viewer's dropdown keeps that manageable, and the map remains the entry point.
- The map's threshold hides single dependencies between domains from the drawing. Readers find them in the detail view or the evidence comments.
