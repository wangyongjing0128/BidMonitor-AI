# Domain Docs

How engineering skills should consume this repo's domain documentation.

## Before exploring, read these

- **`GLOSSARY-MAP.md`** at the repo root. It points to one `GLOSSARY.md` per application context; read each one relevant to the topic.
- **`docs/adr/`** for system-wide decisions.
- The relevant application-scoped glossary and ADRs:
  - Desktop: `apps/desktop/GLOSSARY.md` and `apps/desktop/docs/adr/`
  - Workbench: `apps/workbench/GLOSSARY.md` and `apps/workbench/docs/adr/`
  - Legacy Web: `apps/legacy_web/GLOSSARY.md` and `apps/legacy_web/docs/adr/`

If any of these files don't exist, proceed silently. Don't flag their absence
or suggest creating them upfront. `/domain-modeling`, reached through
`/grill-with-docs` and `/improve-codebase-architecture`, creates them lazily
when terms or decisions are actually resolved.

## File structure

```text
/
├── GLOSSARY-MAP.md
├── docs/adr/                         # System-wide decisions
└── apps/
    ├── desktop/
    │   ├── GLOSSARY.md
    │   └── docs/adr/
    ├── workbench/
    │   ├── GLOSSARY.md
    │   └── docs/adr/
    └── legacy_web/
        ├── GLOSSARY.md
        └── docs/adr/
```

## Use the glossary's vocabulary

When output names a domain concept, use the term defined in the relevant
`GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If a needed concept isn't in the glossary, either reconsider the invented
language or note the gap for `/domain-modeling`.

## Flag ADR conflicts

If output contradicts an existing ADR, surface it explicitly rather than
silently overriding it.
