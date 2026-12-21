# ADR 0001: Deterministic source simulator with isolated ground truth

- **Status:** Accepted (2026-12-20)
- **Context:** The pipeline needs realistic, messy source data from three heterogeneous stores (REST API, daily CSV drop, Postgres OLTP), and every failure must be testable. Real stores cannot be used, and random synthetic data cannot be reproduced or checked.
- **Decision:** Build a simulator that renders all three stores from one world model. Every value is a pure function of `(seed, entity, store, date)`, and data problems come from a seeded chaos calendar. The true values and an event log live in `simulator/_truth/`, which pipeline code never reads.
- **Consequences:** Runs are byte-identical (`make verify`), new days never change history, and later tickets can measure exactly which injected problems the pipeline caught. The cost is that the simulator is a large codebase to maintain, and its realism is limited by open product data (e.g. cleaning products have non-Turkish names).
