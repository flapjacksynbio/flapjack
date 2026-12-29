# Flapjack UI engineering plan — global typed metadata

**Status** Deferred · [UI issue](metadata-ui-issue.md) · [API dependency](metadata-api-engineering-plan.md)

## Handoff to Codex

> Start this frontend change only when scheduled and the release A API is available. Check the deployed contract against the API guide and OpenAPI schema. Implement a shared metadata editor, integrate it into assay upload and existing registry browse screens, and test both editable and read-only workflows. Report contract gaps separately. Leave backend code and migrations unchanged.

## 1. Dependency and scope

Release A adds metadata while preserving the existing UI. The UI work can ship before or after release B removes the old temperature column. Both backend versions must expose the same contract. Use the published API to determine supported fields and permissions. Never infer storage from the release number.

Start with assay upload and the existing study, assay, media, strain, vector and signal browse screens. Reuse the editor on other existing object edit surfaces where supported. Creating new resource browsers, plotting, templates, inheritance and unit conversion are out of scope.

## 2. Client contract

Use the existing client in `flapjack_frontend/src/api`. The paths below include the server prefix. Follow the client's existing relative path convention.

| Action | Request and behaviour |
|---|---|
| Find a definition | Search paginated GET /api/metadatatype/ and GET /api/unit/. Cache by stable key and ignore stale search responses. |
| Create a definition | POST /api/metadatatype/ as an authenticated user. Refresh results after a uniqueness conflict and offer the existing type. Never silently select a different definition. |
| View or edit values | Read the parent's metadata array. PATCH changed entries only, using stable keys. Omitted keys remain unchanged. |
| Remove a value | DELETE /api/{resource}/{id}/metadata/{key}/ for an optional value. Refresh after success. Removing a value leaves the global definition intact. |
| Find objects | Combine search with exact filters such as metadata.ph=7 and numeric ranges such as metadata.ph__gte=7. Reset pagination when filters change. |

Example PATCH body for an assay:

```json
{
  "metadata": [
    {"type": "ph", "value": 7.4},
    {"type": "sealed", "value": false}
  ]
}
```

The example assumes both definitions exist. Use canonical units from the catalogue. Preserve the distinction between an unset field, zero and false. Definition creation persists independently of a parent save. Explain this before confirmation.

## 3. Implementation steps

Paths are relative to `flapjack_frontend/src/Components/`.

1. **Shared controls.** Review `Forms/SelectOrCreate.js` and existing form patterns. Build a controlled editor keyed by definition key. Offer search before creation, exclude assigned keys and show name, description, kind and unit. Explain global visibility before collecting a new definition. Restrict units to the catalogue. Support numeric and integer inputs, text, explicit true/false selection, timezone-aware datetime and allowed choices. Label controls for keyboard and screen-reader users.
2. **Upload.** Integrate with `Upload/uploadForm.js` and `Upload/index.js`. Render temperature once as a required field in °C. Derive the legacy top-level temperature from it and include only additional properties in the optional metadata array inside `init_upload.data`. Keep machine, study, name and description intact. Wait for `ready_for_file` before sending bytes. Leave the later positional DNA, signal and chemical mapping message unchanged.
3. **View and edit.** Add a metadata panel to existing browse rows, starting with `Browse/Assays.js`. Reuse existing permission checks and API capabilities. Keep read-only views available to authorised readers. Save changes with PATCH and make deletion a separate explicit action. Retain unsaved input on validation or network failures. Refresh permissions on denied writes. Never delete a shared definition from the value editor.
4. **Browse.** Extend `Browse/BrowseTable.js` to merge metadata filters with search, limit and offset. Preserve handling of stale responses. Add selectable columns from the catalogue, format units and show a dash for missing values. Keep the existing numeric temperature column without duplication. Read values from list responses to avoid one request per row.

## 4. Verification and rollout

- [ ] Component tests cover all supported controls, zero, false, missing values, duplicate keys, invalid input, keyboard navigation and concurrent definition creation.
- [ ] Mock API tests verify partial updates, explicit deletion, denied writes, retry behaviour, combined filters and pagination. Confirm the same property on two objects has independent values.
- [ ] Exercise uploads with and without optional properties. Inspect the initial payload and subsequent file and mapping steps. Verify results after reloading Browse.
- [ ] Smoke-test against a release A-compatible server as an owner and a read-only user. Check temperature display and sorting, and reuse a custom property on an assay and a medium.
- [ ] Run the frontend tests and production build. Document the workflow and record any unresolved API gaps.

From `flapjack_frontend/` run:

```sh
CI=true npm test -- --watchAll=false
npm run build
```

Deploy the frontend separately after API readiness checks. To roll back, redeploy the previous frontend build. Verify ordinary uploads still work and that legacy edits preserve metadata created by the newer UI. No database rollback is needed.
