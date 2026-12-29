# API — Define and reuse metadata across registry objects without schema changes

[API engineering plan](metadata-api-engineering-plan.md) · [Follow-up UI issue](metadata-ui-issue.md)

## Problem

Flapjack hardcodes metadata as fields on individual registry models. Adding a new property that users can validate, display and filter by requires a database schema change and corresponding changes to the API and frontend. Even when two models need the same property, defining it on one does nothing to make it available on the other.

Users should be able to define a metadata property once, specify its data type and optional unit, and attach values to any supported registry object without a migration or code deployment. Definitions should be unique across the installation. Each object should retain its own values and access permissions.

**Scope** Implement the backend and API only. Users will manage new properties through the API. Defer all UI changes and keep the current frontend working throughout both releases.

## Examples

- Record temperature, pH and shaking speed on an assay. Reuse the pH definition on individual samples when their values differ.
- Record a supplier's lot number as text on a chemical or medium.
- Record a collection date on a strain or sample.

An assay might expose the following metadata through the API.

```json
{
  "metadata": [
    {"type": "temperature", "value": 37, "unit": "°C"},
    {"type": "ph", "value": 7.4, "unit": null}
  ]
}
```

## Proposed implementation

- **Global catalogue.** Add `MetadataType` and `Unit`. Give each definition a stable, unique key, case-insensitively unique name, data type and optional canonical unit. Allow authenticated users to search and create definitions. Protect in-use definitions against changes that would reinterpret existing data.
- **Linked values.** Add `MetadataValue` with typed columns and a Django generic relation to supported registry objects, including studies, assays, samples, strains and media. Enforce one value per object and key. Apply the parent object's permissions to reads, writes and filtering. Keep time series in `Measurement`.
- **API compatibility.** Use one validation and write service for REST, WebSocket uploads and admin edits. Support nested metadata and filters such as `/api/assay/?metadata.ph__gte=7`. Keep the top-level numeric temperature in Celsius on assay responses. Accept existing WebSocket uploads without requiring a metadata array or changing the mapping messages.

## Migration and compatibility

Use the existing `Assay.temperature` field as the first migration to the shared model. Its values are already exposed through the API, upload form and assay browser, so it provides a concrete test of backwards compatibility.

1. **Release A** — Rehearse on a restored PostgreSQL backup. Pause writes, add the tables, seed temperature (°C) and pH, and copy every assay temperature without rounding. Verify one exact match per assay before reopening writes. Keep the original column authoritative and update both representations in one transaction. Retain the existing temperature requirement, payloads and `?temperature=37` filter.
2. **Release B** — After all writers have been upgraded and a fresh audit finds no drift, remove the column in a separate release. Serve legacy reads, writes and filters from metadata. Provide a reverse migration that rebuilds the column from current values, including assays created after cutover.

## Acceptance criteria

- [ ] A user can create a property once, attach different values to an assay and a sample, edit them independently and filter by value without deploying code.
- [ ] The same API supports a text property on a chemical and a date on a strain without model-specific changes.
- [ ] Duplicate definitions, invalid values, incompatible units and conflicting legacy and nested temperatures fail without partial writes.
- [ ] Private values remain inaccessible through lists, filters and alternate routes. Deleting a parent removes only its own metadata.
- [ ] Fresh installs, upgrades and rollback pass on PostgreSQL. Existing IDs, relationships and temperatures, including zero, are preserved. Missing, duplicate or mismatched temperatures block column removal.
- [ ] With the unchanged UI, upload an assay, complete the mapping step, then verify the assay browser displays and sorts temperatures correctly. Existing REST clients still work. API docs and deployment instructions cover both releases.

Defer unit conversion, inheritance, repeatable properties, templates and migration of other hardcoded fields.
