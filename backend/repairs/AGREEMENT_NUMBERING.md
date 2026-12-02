# Repair agreement numbering

Migration `0013_repairrequest_agreement_metadata` adds three nullable columns without defaults or a data backfill. The database enforces uniqueness for assigned numbers and permits multiple NULLs. A claimant referenced by a repair is protected from hard deletion. Repair detail returns the saved claimant ID and name even when the Client has been archived.

Migration `0014_repair_agreement_number_sequence` creates the PostgreSQL sequence `repairs_agreement_number_seq` and a trigger that rejects changes to an assigned number. The migration locks the repair table against writes during initialization. The first reservation returns 1 for an empty set of assigned numbers. If numbers were already stored before this migration, the first reservation is above the highest stored number. Normal reservation uses PostgreSQL `nextval`. The sequence is global, does not cycle, and advances even when a transaction rolls back. Deleting a repair leaves the sequence state intact.

Apply both migrations before deploying code that reads the fields or uses the allocator. The application database role must have `USAGE` or `UPDATE` on the sequence to reserve numbers. The sequence migration is irreversible to preserve the numbering high-water mark. Preserve sequence state during backup, restore, and database moves, including values consumed by deleted repairs or rolled-back transactions. Seeding from current repair rows is only an initialization step. Existing deployments should never reset or recreate the sequence. SQLite applies the metadata migration and skips the PostgreSQL sequence and trigger.

## Future PDF integration

Within one `transaction.atomic(using=...)` block, call `reserve_agreement_number` for the repair. It takes a row lock and returns the locked repair and either its saved number or a new candidate. Validate the generation request and the current rebillable specifications while holding the repair lock. Prepare the PDF with the selected date and claimant. Save the number, date, and claimant together on the locked repair only after PDF preparation succeeds. Return the PDF after the transaction commits. Propagate validation or preparation failures out of the atomic block so any metadata changes roll back. A first attempt can consume a sequence value without issuing an agreement.

Prefill the printing dialog using the repair detail fields. An archived claimant can be displayed using the saved ID and name without looking it up in the active Client list. Use the existing `has_rebillable_items` list field for UI availability and recheck eligibility on the server before generating anything. Apply the same rebillable-items check to site and workshop repairs.

## PostgreSQL tests

From the backend directory, point the existing `DB_*` environment variables at a PostgreSQL test server and run:

```sh
pytest --ds=repairs.tests.postgres_settings --create-db repairs/tests
```

Django creates a separate test database. The database role needs permission to create it. The default SQLite suite skips the PostgreSQL-specific tests.
