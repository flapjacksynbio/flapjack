# Flapjack errors and recovery

Return to the [API guide](index.html.md). Failures are handled differently by HTTP and the four WebSocket routes.

## HTTP

Check the status before decoding a response. DELETE usually succeeds with 204 and no body. Validation errors often have a list of messages under each field, for example `{"password":["This field is required."]}`. Other failures may use `detail`, `non_field_errors` or a single field string. Proxy responses and unhandled exceptions may return HTML.

| Status | Check | Next step |
| --- | --- | --- |
| 400 | Required fields, foreign keys, array types, current password, parent query ID | Read field errors and correct the request. |
| 401 | Missing, expired or invalid credential | Refresh once without the expired bearer header. If refresh fails, sign in again. |
| 403 | Permission denied or object currently in use | Check ownership and dependent records. Shared access is read-only. |
| 404 | Missing or invisible resource, wrong route | Check the base, trailing slash, ID and account. Private studies may be indistinguishable from missing ones. |
| 405 | Wrong method | Check the resource and collection versus detail path in [OpenAPI](openapi.yaml). |
| 5xx | Server or proxy failure | Record the sanitized route, time and request shape. Inspect server logs. Verify existing state before repeating a write. |

## WebSockets

- **Handshake fails.** Verify the exact path, host, protocol, access token and proxy upgrade support. The middleware requests close code 4401 for a missing token or 4403 for an invalid token or user. A server may report HTTP 403 before the upgrade instead. Never paste the authenticated URL into a ticket.
- **Connection open with no result.** Unknown message types may be ignored. Check spelling and whether the body belongs under `parameters` or `data`. Set a timeout for each frame. The example client allows 120 seconds and 64 MiB per frame. Adjust for the workload or request fewer samples.
- **No rows.** Check sample visibility, at least one sample selector, signal IDs and the intersection of filters. Verify raw measurements first. For analyses check vector, biomass, usable time points and controls. For chemical plots check supplement membership. An empty result can be a successful operation.
- **Invalid analysis or plot options.** A terminal `error` frame carries guidance in `data`. Correct the parameter and submit a new request. Do not wait for `finished` or `plot_data` after this error.
- **Unexpected close.** A calculation failure can still terminate a consumer without a structured error. Preserve the last progress and sample identifiers. A percentage of 100 does not imply the terminal frame arrived.
- **Append failed or timed out.** The measurements socket can return an `upload` frame with `data: "error"` and an `error` string. Re-read by sample and signal, then compare times and values before retrying. Repeating an append can duplicate observations.
- **Instrument upload interrupted.** The upload socket sends `{"type":"error","data":"..."}` for handled errors. After `ready_for_file`, inspect `assay/{id}/`, `sample/?assay={id}` and the measurements socket. If the acknowledgement was lost, look up the assay by study and name. A partially written assay may remain. Never automatically delete or recreate it.
