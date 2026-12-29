# Flapjack API engineering plan — global typed metadata

[API issue](metadata-api-issue.md) · [Deferred UI plan](metadata-ui-engineering-plan.md)

**Status** Proposed for implementation · **Baseline** `flapjacksynbio/flapjack` at `330813f` · **Audience** Implementing engineer or Codex agent and release operator

## Handoff to Codex

> Work in the Flapjack repository. Read this plan and compare it with the current branch, especially the registry migration graph. Implement backend-only release A in reviewable changes following the work packages below. Use a disposable PostgreSQL database for migration tests. Report changed files, test results, any deviations and evidence of data preservation. Leave release B for a separate deployment after the release gates pass. Do not run against production or include database dumps in the change.

**Scope** Leave the frontend unchanged in both releases. Expose new metadata features through the API. Defer metadata editors, dynamic forms and new browser columns.

**Goal** An API user can define a property once and attach typed values to different kinds of registry objects. Existing assays retain their exact temperatures and IDs. Existing REST clients and upload workflows continue to work. Adding another property such as shaking speed requires no code change.

**Agreed direction** Definitions are global and unique across a Flapjack installation. Values are linked to individual objects and follow their permissions. Temperature moves out of the assay schema.

**Proposed v1 choices** One value per property per object, one canonical unit per definition, authenticated creation of definitions, and a maintenance window for migration. Keep temperature required for new assays during compatibility rollout. Revisit optional temperature separately when clients can handle missing values. Defer conversion, aliases, repeated values, templates, inheritance, plotting controls and moving other legacy fields. Keep time series in Measurement.

## 1. Data model and invariants

Implement in `flapjack_api/registry/models.py` using the repository's pinned Django version and PostgreSQL. Use native constraints supported by that version.

| Object | Fields and rules |
|---|---|
| Unit | Unique stable key, display name, case-sensitive symbol, optional dimension and ontology URI. Seed Celsius (`celsius`, °C). Administrators maintain units. |
| MetadataType | Immutable lowercase key, display name, description, data kind, optional protected Unit FK, optional ontology URI and nullable creator for audit. Seed `temperature` (number, Celsius) and `ph` (number, unitless). |
| MetadataValue | Protected type FK, ContentType FK, positive object ID, GenericForeignKey and nullable typed columns. Use float for number to match the old field, bigint for integer, text, boolean and timezone-aware datetime. Choice uses the text column with a definition-specific list of allowed strings. |
| HasMetadata | Abstract mixin exposing GenericRelation on Study, Assay, Sample, Media, Strain, Chemical, Supplement, Dna, Vector and Signal. Keep Measurement out of the initial rollout to avoid overhead on high-volume reads. |

- Accept keys matching `^[a-z][a-z0-9_]*$` after trimming and lowercasing. Enforce unique keys and canonical format in PostgreSQL. Enforce unique nonblank display names with a unique index on `lower(btrim(name))`. Return a field error on concurrent collisions. Similar meanings under different names still require human curation.
- Make definitions searchable before creation. Explain that names and descriptions are globally visible. Never include private examples, usage counts or creator details in public responses. Reserve definition edits for administrators. Freeze the meaning, kind and unit of populated types, including referenced unit semantics. Protect seeded keys and deprecate obsolete types without breaking existing reads.
- Add a unique constraint on `(content_type_id, object_id, metadata_type_id)`, which also supports target lookups. Index `(metadata_type_id, numeric_value)` for range filters. Check exactly one value column is populated in the database. Validate kind, choices and units in the write service. Preserve zero and false. Reject nonfinite numbers on new writes.
- A generic target lacks a database FK. Resolve targets only through an allowlist and permission-filtered parent querysets. Lock the parent row during writes and coordinate deletes with the same lock before Django collects related rows. Test cascades and add an orphan audit for out-of-band deletes. Avoid raw target IDs supplied by metadata clients.
- Metadata on a reused object such as a Strain is visible wherever that object is visible. Put experiment-specific notes on the assay or sample. Test this distinction with two studies sharing a strain.

## 2. API and compatibility with the current UI

Use stable keys on the wire. Store the unit once on the definition. Return its symbol with the value, accept omission on input, and reject conflicting units. Example fields from an assay response during and after rollout:

```json
{
  "id": 42,
  "temperature": 37,
  "metadata": [
    {"type": "temperature", "value": 37, "unit": "°C"},
    {"type": "ph", "value": 7.4, "unit": null}
  ]
}
```

| Interface | Contract |
|---|---|
| GET /api/metadatatype/ and /api/unit/ | Searchable catalogue. POST /api/metadatatype/ creates a global definition for authenticated users. |
| Parent POST, PUT and PATCH | Accept nested metadata. Upsert supplied keys, preserve omitted keys, reject duplicate or unknown keys. An empty array changes nothing. Explicitly delete optional values via DELETE /api/{resource}/{id}/metadata/{key}/. |
| Legacy temperature | Accept the existing top-level field and emit it as a JSON number in Celsius on list and detail responses, including zero. If both forms are present they must agree after validation. Reject conflicts atomically. Preserve the existing temperature requirement on creation and prevent deletion during compatibility support. |
| Filtering | Preserve /api/assay/?temperature=37. Add /api/assay/?metadata.temperature=37&metadata.ph__gte=7. Support exact and numeric range lookups with an explicit allowlist. Combine filters with AND using one correlated EXISTS per key. Reject invalid keys and lookups. |
| Upload | Keep accepting init_upload with name, machine, description, temperature and study. Accept numeric temperature strings as before. Nested assay metadata is optional. Preserve the ready_for_file handshake. Preserve the separate existing metadata message used for positional DNA, signal and chemical mappings. |

**Handoff to the UI team** Publish the contract with release A. Document the catalogue search and pagination parameters, definition fields (including choices and units), parent permissions, validation errors and upload examples in OpenAPI and the API guide. Provide example responses for editable and read-only objects. The UI can ship independently after A. Release B must preserve the same contract and requires no frontend deployment.

**Work packages for release A**

1. **Schema and migration.** Implement the models, constraints, seed, backfill, audit command and migration tests in section 3. Keep the legacy column. Add the migrations and compatible writers to the same release.
2. **Write service and access.** Centralise validation and persistence in `registry/metadata.py`. Save parent and values in one transaction. Apply the parent's create, edit and delete restrictions, including owner and in-use rules in `registry/permissions.py`. A collaborator with read access cannot edit metadata. Route REST, `registry/consumers.py::_create_assay` and Django admin through the service or disable unsupported admin writes. Audit direct ORM creates, updates, fixtures and imports. Bulk updates bypassing the service must not change temperatures.
3. **Read paths.** Update `registry/serializers.py`, `views.py` and `urls.py`, including nested and alternate routes such as assays_in_study. Prefetch values with types and units. Start from existing visibility-filtered querysets. Keep measurement bulk import and export formats unchanged. During release A the old column is authoritative for temperature, and every supported write updates its metadata copy atomically. Read both temperature representations from the same authority.
4. **Compatibility tests.** Add backend regression tests using the current payloads in `flapjack_frontend/src/Components/Upload/index.js` and the response fields consumed by `Browse/Assays.js`. Exercise the same tests before and after column removal. Confirm that updating an assay through a legacy request preserves unrelated metadata.
5. **Documentation and evidence.** Update `docs/api/openapi.yaml`, `docs/api/index.html.md` and the deployment notes. Document global visibility, creation, update, deletion, filters and compatibility. Include migration audit results and test outcomes in the PR without exposing private data.

## 3. Migrating existing installations

The baseline registry leaf is `0033_sample_strain_many_to_many`. Verify it before coding. Renumber the proposed migrations if the branch has advanced. Never edit applied migrations. The current upload form and browser label temperatures °C. Confirm that convention with operators of installations using custom importers. Do not infer units from magnitude.

### Release A — add, copy and verify

| Proposed migration | Operation |
|---|---|
| 0034_metadata_models | Add tables, constraints and indexes. Declare dependencies on contenttypes and the user model as needed. Leave Assay.temperature unchanged. |
| 0035_seed_metadata | Create canonical definitions and units by key. Validate any existing definitions against expected names, kinds and units. Abort on conflict. |
| 0036_backfill_assay_temperature | Copy and verify every assay in a data migration. Fail the migration on mismatches. |

Use historical models from `apps.get_model` and the database alias from `schema_editor.connection.alias`. Resolve or create the assay ContentType using app label and model name because a fresh install may not have run post_migrate yet. Never hardcode primary keys or import live service code into a migration.

Use a set-based PostgreSQL INSERT … SELECT or bounded batches over primary keys. Copy the stored float directly without rounding or truthiness checks. On retries insert missing rows only and report conflicting existing values. Never silently replace conflicts. Run the verification inside the migration and provide the same checks in a read-only management command, proposed as `audit_metadata`, with nonzero exit on failure.

**Pass criteria before reopening writes and again before release B**

- Assay count equals the count of temperature assignments scoped to the assay ContentType. Each assay has exactly one matching row. Check both directions with anti-joins to detect missing and orphaned rows even when totals match.
- Zero mismatches under PostgreSQL `IS DISTINCT FROM` comparing legacy and numeric values. Check type, column and canonical unit. Flag nulls or nonfinite legacy data for operator resolution before cutover. Never substitute a default.
- No duplicate assignments or dangling targets. Compare before/after assay IDs and study links, sample-to-assay links and measurement counts on the frozen snapshot. No sample or measurement rewrites.
- Exercise legacy create, update, filter and upload plus new metadata reads and writes on a restored copy. Record elapsed time, lock duration and row counts to size the maintenance window.

### Release B — remove the column in a later deployment

Ship only after a successful release A observation period, a clean audit, tested rollback and confirmation that no remaining server, admin task, import script or direct SQL consumer requires the column. Keep the legacy API field and query parameter backed by metadata. Replace ORM references and test factories before deploying. Do not ship the removal migration in release A because an ordinary migrate would apply it immediately.

Proposed `0037_contract_assay_temperature` operations in order:

1. Run a self-contained parity check against the historical models. Abort on any drift.
2. Alter the legacy column to nullable so reversing removal can recreate it on a populated table.
3. Add a RunPython operation with a forward no-op and a reverse function that copies current metadata temperatures back to the restored column and validates every row.
4. Remove the column. Leave the shared metadata tables and values intact.

In reverse order Django recreates the nullable column, repopulates it, then restores NOT NULL. Test this with assays created and edited after release B. Keep the required-temperature rule until this rollback path is retired. A fresh install must also migrate from zero through the latest release without manual seeding.

## 4. Operator runbook

1. Rehearse on an isolated PostgreSQL restore with the intended application image. Check `DEPLOYMENT.md`, `LOCAL_DOCKER.md` and `docs/deployment/azure.md` for the target environment. Local Compose auto-runs migrations on API startup. Production Compose uses an explicit migration step. Keep the rehearsal separate from the live database.
2. Schedule a write pause. Block inbound traffic, drain uploads and stop all old writers including admin tasks and workers. Confirm database identity and migration state. Take a consistent backup, record the deployed revision and verify restoration in a scratch database. Use `scripts/backup_db.sh` only for the matching Compose DB configuration or the managed database's backup tooling. Keep dumps private.
3. In a one-off container or shell with the new release and correct database settings, run the following from `flapjack_api/`. The audit command is a deliverable of release A. In release B it must support metadata-only checks after removal. Run the release A parity audit immediately before B.

   ```sh
   python manage.py showmigrations registry
   python manage.py migrate --plan
   python manage.py migrate
   python manage.py audit_metadata
   ```
4. Check the plan before executing migrate. Stop if it contains unreviewed migrations. Verify the pass criteria, start only compatible processes, smoke-test under restricted traffic, then reopen writes. Monitor validation errors, upload failures and list latency. Repeat the parity audit during release A and before cleanup.

### Recovery decisions

| Failure | Response |
|---|---|
| Migration or verification fails | Keep writes paused. Inspect applied migrations and failed checks. Fix the cause and retry, or return to the last compatible image and verified database state. Never fake migration history. |
| Roll back release A application | Leave additive tables in place. The old image can use the intact column. Freeze metadata editing. Old writers can cause drift, so before redeploying A reconcile legacy temperatures and deleted targets during a write pause, then rerun parity checks. The applied migration will not rerun automatically. |
| Roll back release B application | Pause writes and take a fresh backup. Using the B image, inspect the reverse plan and migrate registry back to the release A leaf. Verify restored column parity before starting A. Stop on missing values. |
| Restore required | Restore the verified snapshot to a separate database and validate it with the matching image. Account for all writes since the snapshot before switching over. Do not overwrite newer data without a recovery decision. |

## 5. Acceptance checklist

- [ ] PostgreSQL migration tests cover an empty install, populated 0033 → A, repeated copy, conflicting data, A → B and B → A with intervening writes. Include 0, negative, fractional and repeated temperatures across independent assays.
- [ ] Concurrent duplicate definitions and duplicate assignments cannot bypass constraints. Wrong kinds, units, choices, ambiguous payloads and invalid lookups fail without partial writes.
- [ ] Two different target models with the same numeric ID can hold different values for the same key. Deleting either leaves the other untouched. Parent cascade and concurrent delete tests pass.
- [ ] Anonymous, shared, owner and unrelated users see and edit exactly what parent permissions permit. Filters, alternate routes and catalogue search reveal no private values.
- [ ] Create a custom property through the API, use it on an assay and a sample, edit and filter it, then reload. No schema change needed.
- [ ] With the unchanged frontend, upload an assay, complete the existing mapping step, then verify that the assay browser shows °C and sorts numeric temperatures correctly, including zero. Repeat after column removal.
- [ ] List query counts stay bounded as page size increases. Existing analysis and bulk tests still pass. Record the test environment, audit counts and rollback rehearsal outcome.

Suggested checks in the configured test environment, using a disposable database:

```sh
# From flapjack_api/
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test registry analysis
```
