# Repair agreement numbering

Migration `0013_repairrequest_agreement_metadata` adds three nullable columns without defaults or a data backfill. The database enforces uniqueness for assigned numbers and permits multiple NULLs. A claimant referenced by a repair is protected from hard deletion. Repair detail returns the saved claimant ID and name even when the Client has been archived.

Migration `0014_repair_agreement_number_sequence` creates the PostgreSQL sequence `repairs_agreement_number_seq` and a trigger that rejects changes to an assigned number. The migration locks the repair table against writes during initialization. The first reservation returns 1 for an empty set of assigned numbers. If numbers were already stored before this migration, the first reservation is above the highest stored number. Normal reservation uses PostgreSQL `nextval`. The sequence is global, does not cycle, and advances even when a transaction rolls back. Deleting a repair leaves the sequence state intact.

Apply both migrations before deploying code that reads the fields or uses the allocator. The application database role must have `USAGE` or `UPDATE` on the sequence to reserve numbers. The sequence migration is irreversible to preserve the numbering high-water mark. Preserve sequence state during backup, restore, and database moves, including values consumed by deleted repairs or rolled-back transactions. Seeding from current repair rows is only an initialization step. Existing deployments should never reset or recreate the sequence. SQLite applies the metadata migration and skips the PostgreSQL sequence and trigger.

## Printing API

`POST /api/repair/requests/{id}/agreement/` accepts `agreement_date` (ISO date) and `agreement_claimant` (Client ID). It requires `repairs.print_repairrequest_claim` and returns a PDF attachment named `repair-agreement-{number}.pdf`. Errors use the ordinary JSON API format, including when the client requests PDF.

The service locks the repair, validates its current data, reserves or reuses the number, and renders the PDF in one transaction. It saves the number, date, and claimant together after rendering and commits before returning the attachment. A failed first render can leave a sequence gap.

Prefill the printing dialog from the repair detail response. An archived claimant can be printed again when it matches the repair's saved claimant. A positive `rebillable_sum` indicates that the request has a reimbursement amount to print. The server validates site and workshop repairs and all three logistics operations, including replacement. An agreement includes the positive `rebill_amount` of each rebillable specification item. A zero total returns a JSON validation error before any number is reserved. Valid changes to the operation type preserve the assigned number, and reprints use the current reimbursement amounts.

## PostgreSQL tests

From the backend directory, point the existing `DB_*` environment variables at a PostgreSQL test server and run:

```sh
pytest --ds=repairs.tests.postgres_settings --create-db repairs/tests
```

Django creates a separate test database. The database role needs permission to create it. The default SQLite suite skips the PostgreSQL-specific tests.
