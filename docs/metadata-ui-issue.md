# UI — Add reusable metadata editing to upload and registry browsing

**Deferred** Depends on release A of the [metadata API](metadata-api-issue.md). The [UI engineering plan](metadata-ui-engineering-plan.md) covers this separate frontend change. Database cleanup can ship independently.

## Problem

The current upload form and browser expose a fixed set of fields. Once the API supports arbitrary metadata, users still need a way to discover and reuse properties without writing API requests or waiting for a custom form.

For example, a researcher should be able to add pH and shaking speed during assay upload, or reuse a supplier lot number definition on different media. Users need to know which definitions are shared globally and who can see each value.

## Proposed changes

- Build one editor that searches the global catalogue before offering to create a definition. Show the data type, description and canonical unit. Make clear that new definitions are visible across the installation.
- Generate controls for numbers, integers, text, booleans, dates with times and choices. Explain validation errors next to the affected value.
- Use the editor during assay upload and on existing registry browse screens. Keep temperature required in Celsius and preserve the file upload and mapping steps.
- Let users select metadata columns and filter results. Respect the parent object's edit permissions and show values read-only where appropriate.

## Acceptance criteria

- [ ] Create a property once, reuse it on an assay and a medium, and verify independent values after reloading.
- [ ] Upload an assay with temperature and optional pH. Verify both in Browse and confirm the existing upload path still works with temperature alone.
- [ ] Edit or remove an optional value without losing other properties. Distinguish missing values from zero and false.
- [ ] Search and metadata filters work together across pages. Temperature appears once and still sorts numerically.
- [ ] Read-only users can inspect permitted values. Failed writes preserve the user's input and explain the error.

No database migration, API redesign, unit conversion, templates or analysis controls are included.
