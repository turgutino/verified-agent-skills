# Engine-Specific Locking Behavior — Deep Reference

Supplementary detail for `database-migration-safety`. Locking behavior for "the same" migration operation genuinely differs by engine — a blanket rule is wrong for at least one of them.

## `ADD COLUMN`

| Engine | Behavior |
|---|---|
| PostgreSQL 11+ | `ADD COLUMN ... DEFAULT <constant>` is metadata-only (no table rewrite, near-instant) as long as the default is a constant, not a function call like `now()` or `random()`. Adding without a default, or with a constant default, is safe on any size table. |
| PostgreSQL <11 | `ADD COLUMN ... DEFAULT` rewrites the entire table — same risk profile as MySQL below. |
| MySQL/InnoDB (8.0+) | `ADD COLUMN` is usually an "instant" DDL operation (metadata-only) for simple cases, but falls back to a full table rebuild for some column types/positions — check `ALGORITHM=INSTANT` support for the specific case rather than assuming. |
| MySQL (older/`ALGORITHM=COPY` fallback) | Full table rewrite, exclusive lock for the duration — genuinely dangerous on a large table. |

## `CREATE INDEX`

| Engine | Behavior |
|---|---|
| PostgreSQL | `CREATE INDEX` takes a lock that blocks writes for the duration. `CREATE INDEX CONCURRENTLY` avoids this (allows reads/writes throughout) at the cost of taking longer and not running inside a transaction block — and it can fail partway, leaving an invalid index that must be dropped and retried. |
| MySQL/InnoDB | Online DDL (`ALGORITHM=INPLACE`) allows concurrent DML for most index creation since 5.6+ — check the specific case, but this is less of a manual-workaround situation than Postgres. |

## `ADD CONSTRAINT` (foreign key, unique, check)

- Both Postgres and MySQL validate the constraint against **all existing rows** when added, which requires scanning the full table — this is the expensive part, not the constraint metadata itself.
- Postgres supports `ADD CONSTRAINT ... NOT VALID` followed by a separate `VALIDATE CONSTRAINT` — the first step takes a brief lock (metadata only, doesn't scan), the second step validates without blocking writes (it takes a lighter lock). This two-phase approach avoids a single long-held blocking scan.
- MySQL does not have an equivalent "add now, validate later" split for most constraint types — the validation happens as part of the same DDL operation.

## Batching bulk `UPDATE`/`DELETE`

- A single `UPDATE`/`DELETE` touching millions of rows in one transaction holds row locks for the duration and, on Postgres specifically, can cause significant bloat (dead tuples) and WAL (write-ahead log) growth, since MVCC keeps old row versions until vacuumed.
- Standard batching pattern: `WHERE id BETWEEN ? AND ?` (or a cursor-based equivalent) in a loop, each batch its own transaction, with a small delay between batches to let replication/replicas catch up and avoid sustained lock pressure. Batch size (1,000-10,000 rows is a common range) depends on row size and how tolerant the system is of the total operation taking longer in exchange for lower peak impact.

## The universal takeaway

None of the above is a reason to avoid schema changes — it's a reason to check the *specific* engine and version before assuming a locking behavior, since the same SQL text can be instant on one engine/version and a multi-hour outage-risk on another. When in doubt and the table is large, prefer the online/concurrent variant if the engine offers one, even if it takes longer.
