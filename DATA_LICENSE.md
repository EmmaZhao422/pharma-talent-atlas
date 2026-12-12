# Data licence note

- **Code** (everything under `src/`, `scripts/`, `tests/` except `tests/fixtures/`): MIT,
  see `LICENSE`.
- **Derived data** (`data/snapshots/`, `data/features/`, the tables and JSON files built
  from them, `registry/companies.yaml`, `src/talent_atlas/resources/`): Creative Commons
  Attribution 4.0 International (CC BY 4.0). Cite as: *Pharma Talent Atlas, Emma Zhao,
  https://github.com/EmmaZhao422/pharma-talent-atlas, accessed <date>*.
- **Job postings themselves** (titles, descriptions, the pages linked by `apply_url`)
  belong to the employers. This project stores facts about them and links to the original
  pages. Description text is not redistributed. `tests/fixtures/` contains a small number
  of recorded public pages and API responses, kept only so that the parsers can be tested;
  they are not covered by the CC BY licence and will be removed on request.
- **Research notes** under `docs/research/` cite their sources inline.

This note describes intent and is not legal advice; the licence choice for derived data
should be confirmed during the legal review listed in `docs/legal_ethics.md`.
