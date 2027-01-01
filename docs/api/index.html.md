# Flapjack API guide

Use HTTP to authenticate, edit the registry and transfer measurement tables. Use WebSockets for bulk observations, instrument files, analysis and Plotly figures. All examples use the current Django routes. Examples with numeric IDs assume those records already exist. Discover IDs on the target instance before writing.

| For | Start here |
| --- | --- |
| HTTP clients and code generators | [OpenAPI 3.0](openapi.yaml) |
| Streaming clients and agents | [AsyncAPI 3.0](asyncapi.yaml), written from the **client** perspective |
| Working Python calls | [pyFlapjack](https://github.com/flapjacksynbio/pyflapjack), Python 3.9+ |
| Failed requests or incomplete writes | [Errors and recovery](_errors.md) |
| Implementation and tests | [Code map](../code-map.md) |

## Connect

Run the [local Docker stack](../../LOCAL_DOCKER.md) or ask the operator for the public API URL. With the default local ports, try these read-only requests.

```sh
curl -fsS http://localhost:8000/api/info/
curl -fsS 'http://localhost:8000/api/study/?limit=5'
```

`GET /api/info/` returns `name`, `version`, `http_api` and `ws_api`. Check the returned hosts against the intended deployment before sending credentials. The default bases are `http://localhost:8000/api/` and `ws://localhost:8000/ws/`. Use HTTPS and WSS remotely. Append relative paths below exactly once. HTTP routes end in a slash. WebSocket routes do not.

### Python quick start

Use **pyFlapjack** (import name `flapjack`). The examples use the updated client checkout.
Starting at the Flapjack repository root with the client in `../pyflapjack`, install it
in a separate environment from the Django server. Use a shell or secret manager to set
`FLAPJACK_USERNAME` and `FLAPJACK_PASSWORD`. The username may be an email. Alternatively
supply `FLAPJACK_ACCESS_TOKEN` and optionally `FLAPJACK_REFRESH_TOKEN`.

```sh
python3 -m venv /tmp/flapjack-client
. /tmp/flapjack-client/bin/activate
python -m pip install -e ../pyflapjack
export FLAPJACK_HTTP_API=http://localhost:8000/api/
export FLAPJACK_WS_API=ws://localhost:8000/ws/
```

Run the Python blocks in the same session. For a read-only check, stop after this block.

```python
from flapjack import Flapjack

api = Flapjack.from_env()
print(api.info())
for study in api.pages("study"):
    print(study["id"], study["name"], study["is_owner"])
```

### Authentication

Send HTTP bodies as JSON. For protected HTTP calls set `Authorization: Bearer <access>`. Use only the **access** JWT as the URL-encoded `token` query parameter on each socket. Redact query strings, headers and credentials from logs. Keep the refresh token out of socket URLs. Use a fresh connection after renewal.

| Relative HTTP path | Method and body fields | Successful result |
| --- | --- | --- |
| `auth/register/` | POST `username, email, password, password2` | 201, access and refresh. Passwords must match. |
| `auth/log_in/` | POST `username, password` | 200, access, refresh, username, email |
| `auth/refresh/` | POST `refresh` without stale Authorization header | 200, new access. Keep the refresh token. |
| `auth/user_info/` | GET | Username, email, first and last name |
| `auth/change_username/` | POST `current_password, username` | Updated username and detail |
| `auth/change_email/` | POST `current_password, email` | Updated email and detail |
| `auth/change_password/` | POST `current_password, new_password, new_password2` | Replace both tokens. Prior refresh sessions are revoked. |
| `auth/log_out/` | POST `refresh` with valid access header | Supplied refresh token blacklisted. Access remains valid until expiry. |

The first three calls allow anonymous access. The remaining calls require a valid access token. pyFlapjack refreshes once on HTTP 401 or a rejected 401/403 socket handshake when a refresh token is available. Use `api.refresh()` to renew explicitly and `api.log_out()` to end the session.

## Navigate the registry

A **study** contains assays. An **assay** contains samples, usually wells or colonies. A **sample** has a row, column, optional medium and vector, a set of strains and a set of supplements. A vector groups DNA parts. A supplement pairs a chemical with a concentration in mol/L. A **measurement** is one value at one time for a sample and signal. Use hours for time and °C for assay temperature. The UI calls vectors *plasmids* and strains *chassis*.

For ordinary resources, GET the collection or `resource/{id}/`. POST to the collection to create (201). PATCH the detail to change fields (200), PUT for full replacement, DELETE for removal (204, empty body). Deleting a parent may cascade. GET a record again after a write if you need its full representation. Collection responses have `count`, `next`, `previous` and `results`. Follow pages until `next` is null. The default limit is 100. Use `limit` and `offset`, or the client's `pages` iterator.

| Resource | Required POST fields | Optional fields and notes |
| --- | --- | --- |
| `study/` | name, description, public | doi (URL), shared_with (email array) |
| `assay/` | study, name, machine, description, temperature | study is an ID |
| `media/`, `strain/` | name, description | Strain names are globally unique. |
| `dna/` | name | DNA part with optional `sequence` |
| `vector/` | name, dnas | Array of DNA IDs. GET `vectorall/` expands parts. Use `vector/` for writes. |
| `chemical/` | name, description | pubchemid (integer or null) |
| `supplement/` | name, chemical, concentration | chemical is an ID |
| `sample/` | assay, row, col, strain | strain is an **array of IDs**. media and vector accept an ID or null. Set supplements and sboluri by PATCH after POST. |
| `signal/` | name, description | color, e.g. `#00aa00` or `green` |
| `measurement/` | sample, signal, time, value | sample and signal are IDs. No sboluri. |

Registry entities except measurements accept optional `sboluri` URLs, subject to the sample creation rule above. The server sets the owner. Ordinary collections support `?id=`, `?search=` and resource filters in OpenAPI. For exact matching use e.g. `assay/?study=12`, `sample/?assay=20&row=1` or `measurement/?sample=30&signal=5`. Search fields vary. HTTP query values are scalar IDs, unlike the arrays on sockets.

Anonymous reads cover public studies and their related data. Authenticated users can also see their own and shared studies, plus owned reusable records. Writes to studies and their assay, sample and measurement hierarchy require ownership. A collaborator has read access. Media, strain, supplement, chemical and signal edits require ownership and no dependent records. DNA and vector edits check ownership of all studies using them.

### Sharing and related lookups

- GET `user/?identifier=...` with an exact username or email. Check the returned account before sharing. A blank lookup returns no accounts.
- GET `study/{id}/` for `is_owner` and `is_shared_with_me`. Only the owner receives populated `collaborators` and `shared_with`. PATCH `{"shared_with":["person@example.org"]}` **replaces** the list. Preserve existing entries when adding one. A collaborator can POST an empty object to `study/{id}/leave/`.
- GET `assays_in_study/?id=12` for the assays in study 12. GET `vector_in_assay/`, `strain_in_assay/`, `media_in_assay/` or `signal_in_assay/` with `?id=20` for assay 20. These authenticated read-only collections are paginated. Their detail URLs also require the parent query parameter.

### Create a small dataset

Run this only in a disposable instance or a workspace where you intend to create records. Each call persists immediately. Keep the returned IDs for later examples.

```python
from uuid import uuid4

def create(resource, **fields):
    return api.insert(resource, **fields)["id"]

study_id = create("study", name="Demo", description="API example", public=False)
assay_id = create("assay", study=study_id, name="A", machine="Reader",
                  description="Example plate", temperature=30)
strain_id = create("strain", name="Demo-" + uuid4().hex, description="Example")
dna_id = create("dna", name="Insert")
vector_id = create("vector", name="Vector A", dnas=[dna_id])
media_id = create("media", name="Medium A", description="Example")
sample_id = create("sample", assay=assay_id, row=1, col=1,
                   media=media_id, vector=vector_id, strain=[strain_id])
gfp = create("signal", name="GFP", description="Reporter", color="green")
od = create("signal", name="OD", description="Biomass", color="blue")
for signal_id, scale in [(gfp, 20), (od, 1)]:
    api.upload_measurements([
        {"Time": i, "Measurement": scale * (i + 1)} for i in range(6)
    ], sample=sample_id, signal=signal_id)
query = {"sample": [sample_id], "signal": [gfp]}
print(api.measurements(**query)["Measurement"])
```

To attach a chemical, create a chemical and supplement, then PATCH the sample with `{"supplements":[42]}` using the actual supplement ID. Relationship arrays replace the current set. Use the chemical ID for analysis.

## Bulk measurement transfers

Use these authenticated HTTP endpoints for tabular datasets. Existing WebSocket analysis and instrument import formats still work. Each record holds **one measurement**. For a time series repeat the sample coordinates for each signal and time.

### Download

`GET /api/bulk_export/?assay=3&limit=5000` returns a JSON object with `results` and `next_after`. Results are ordered by increasing measurement ID. Set `after` to the returned cursor until `next_after` is null. Keep filters unchanged between requests. Each page is a fresh query, so avoid editing the source during a transfer.

- Combine scalar ID filters `study`, `assay`, `sample`, `vector`, `strain`, `signal` and inclusive `time_min`, `time_max` in hours. With no filters the export covers all owned, shared and public studies visible to the authenticated user.
- Use `limit` from 1 to 5000 (default 5000). For `format=csv` or `format=jsonl`, follow the `X-Next-After` response header until absent. Each CSV page has its own header. HTTP gzip is negotiated automatically.
- Columns are `measurement_id, study_id, assay_id, sample_id, row, col, vector_id, vector_name, media_id, strain_ids, supplement_ids, signal_id, signal_name, time, value`. Strain and supplement IDs are arrays, represented as JSON lists in CSV. Missing vector and medium fields are null in JSON and empty in CSV. Treat CSV names as text when opening in spreadsheets.

### Upload

`POST /api/bulk_import/` accepts 1–5000 rows as JSON. Use an existing assay you own. Example for an endpoint dataset:

```json
{
  "assay": 3,
  "dry_run": true,
  "rows": [
    {"row": 1, "col": 1, "signal_id": 4, "time": 0, "value": 0.25, "vector_name": "Example"}
  ]
}
```

- The DNA endpoint and bulk imports accept an optional `sequence` of IUPAC DNA letters (`ACGTRYSWKMBDHVN`). The API removes whitespace and converts letters to uppercase. Blank, null and oversized sequences (over 100,000 bases) become null. The server logs a warning for oversized sequences. Invalid letters within the limit return HTTP 400.
- In bulk imports, include `sequence` only for new samples with `vector_name` and no `vector_id`. Repeat the same sequence for each reading of that sample. Bulk exports omit sequences.
- Required row fields are nonnegative integer `row` and `col`, an owned `signal_id`, and finite `time` and `value`. Optional sample metadata includes `vector_id`, `vector_name`, `media_id`, `strain_ids` and `supplement_ids`. Use owned IDs for new samples. Source measurement, study, assay and sample IDs and signal names are ignored. Remap reference IDs before moving data between installations.
- Coordinates identify one sample within the destination assay. Use consistent metadata for each sample. An existing vector ID reuses that vector. A name alone creates a DNA entry and vector per new sample, even if names repeat. Existing samples must be unambiguous and match supplied metadata. No existing metadata is updated.
- Validation with `dry_run: true` returns 200 and predicted counts without writes. Omit it or set false to commit. A 201 response includes `dry_run`, `measurements_created`, `samples_created`, `vectors_created`, plus `sample_ids` and `measurement_ids` in input order.
- A duplicate (coordinates, signal, time), invalid field or conflicting metadata rejects the entire request with 400. An inaccessible destination returns 404. Each request commits independently. After interruption, check the destination before resending any unconfirmed batch. Preserve the original coordinates when resuming.

```python
for frame in api.iter_measurements(assay=source_id, batch_size=1000):
    api.bulk_import(destination_id, frame)
api.bulk_export(assay=destination_id, filename="copy.csv")
```

## WebSocket conventions

Open `<ws_api><relative-path>?token=<encoded-access>`. Send JSON text frames, except the single file frame described below. Each operation uses one connection in the example client. Wait for the terminal message and close the socket. There are no request IDs for matching concurrent replies. A connection closing early is a failed or indeterminate request.

| Relative path | First client type | Server replies |
| --- | --- | --- |
| `registry/measurements` | `measurements` | One `measurements` |
| `registry/measurements` | `upload` | One `upload` with success or error |
| `analysis/analysis` | `analysis` | Zero or more `progress_update`, then `finished` |
| `plot/plot` | `plot` | Zero or more `progress_update`, then `plot_data` |
| `registry/upload` | `init_upload` | Interactive exchange ending in `creation_done` or `error` |

### Query and decode measurements

```json
{"type":"measurements","parameters":{"study":[12],"assay":[20,21],"signal":[5]}}
```

Use **at least one nonempty** array of integer IDs under `study`, `assay`, `sample`, `media`, `strain` or `vector`. The server matches any ID within a list and intersects lists. A strain filter matches a sample with any selected member. Omitted or empty arrays leave that dimension unrestricted. A signal list alone selects no samples. Omitting `signal` includes all signals. Use the study ID directly to include all of its assays without listing them first.

A reply looks like this abbreviated frame.

```json
{"type":"measurements","data":"{\"Sample\":{\"0\":30},\"Signal_id\":{\"0\":5},\"Time\":{\"0\":0},\"Measurement\":{\"0\":20}}"}
```

Parse the frame, then parse its **string** `data`. The result maps column names to objects keyed by row index strings. Join columns by those keys, which can be nonconsecutive. Empty results can be `{}`. `api.measurements(**query)` returns a pandas DataFrame directly.

- `Sample` and `Signal_id` are IDs. `Signal`, `Study`, `Assay`, `Media` and `Vector` are names. Resolve foreign keys through REST if IDs are needed.
- `Strain` joins sorted names with `+`. The other columns include `Time`, `Measurement`, `Row`, `Column` and `Color`.
- Supplement metadata includes `Chemical_id` as a list and numbered fields such as `Chemical_id1`, `Chemical1`, `Supplement1` and `Concentration1`. Missing values can be null. Do not assume the same chemical occupies position 1 in every sample.

### Append observations

Send this to `registry/measurements`. Use one sample and one signal per message. The table is JSON **inside a string**. The Python client accepts records or a DataFrame and serializes them. Both records and columns work with the server's pandas reader.

```json
{"type":"upload","parameters":{"sample":[30],"signal":[5]},"data":"[{\"Time\":0,\"Measurement\":20},{\"Time\":1,\"Measurement\":40}]"}
```

Expect `{"type":"upload","data":"success"}` or `{"type":"upload","data":"error","error":"..."}`. Use nonempty rows with finite values. Append has no deduplication. Check the existing rows before retrying a write.

## Run an analysis

```json
{"type":"analysis","parameters":{"sample":[30],"signal":[5],"analysis":{"type":"Mean Expression","biomass_signal":6}}}
```

Each `progress_update` has a top-level integer `progress` (0–100) and string `data` containing one sample's table. Decode each table separately. A final `{"type":"finished"}` contains no accumulated data. A valid empty query can return only that message.

```python
analysis = {"type": "Mean Expression", "biomass_signal": od}
for table in api.iter_analysis(analysis=analysis, **query):
    print(table["Expression"])  # Demo mean is 70
# Or get a single DataFrame with api.analysis(**query, **analysis).
```

Names and case matter. Parameters belong directly inside `analysis`. Supply signal and chemical **IDs**. The following are supported combinations for clients.

| Exact type | Inputs and output |
| --- | --- |
| `Background Correct` | Corrected `Measurement`. Analysis socket only. |
| `Velocity`, `Mean Velocity`, `Max Velocity` | Time series or summary in `Velocity`. Set smoothing windows. |
| `Mean Expression`, `Max Expression` | Background-corrected summary in `Expression` per sample and signal name. |
| `Expression Rate (indirect)` | `biomass_signal` and smoothing windows. Derivative divided by smoothed biomass, in `Rate`. |
| `Expression Rate (direct)` | `biomass_signal`, `degr` and `eps_L`. Fitted `Rate`. |
| `Expression Rate (inverse)` | `biomass_signal`, `degr`, `eps` and `n_gaussians`. Inverse estimate in `Rate`. |
| `Alpha` | `biomass_signal`, `ndt`. Fits growth and reports the signal versus biomass slope in `Alpha`. |
| `Rho` | Alpha inputs plus `ref_signal`. Include the reference among selected signals. `Rho` is Alpha divided by the sample's reference Alpha. |
| `Induction Curve` | `analyte` and a summary `function`. Adds `Concentration`. |
| `Heatmap` | Distinct `analyte1` and `analyte2` and a summary `function`. Adds `Concentration A` and `Concentration B`. |
| `Kymograph` | `analyte` and `function` of `Expression Rate (direct)` or `Expression Rate (indirect)`. |

Summary functions are `Mean Expression`, `Max Expression`, `Alpha` or `Rho`. Pass the function's parameters alongside `function`. For example, `{"type":"Induction Curve","function":"Mean Expression","analyte":9,"biomass_signal":6}`. Select samples containing the requested chemicals and multiple concentration levels for a useful plot.

**Data requirements and defaults**

- Except for velocity variants, analyses apply background correction first and exclude samples with no vector from the output. Controls are matched by assay and medium IDs. Vector-free, strain-free wells supply the medium baseline for biomass. All vector-free wells supply the other baseline. Use aligned time grids. Missing control sets can result in zero subtraction.
- Set `biomass_signal` to identify biomass. Rate and ratiometric methods fetch this signal separately. Provide positive biomass with overlapping time points. `remove_data` defaults to false. When true, `bg_correction` scales the control standard deviation and `min_biomass` sets a biomass floor (both default 0). Filtering can remove the prefix through the last rejected point.
- Use `smoothing_type: "savgol"` and odd integer `pre_smoothing` and `post_smoothing` windows (default 21 each, use 3 for a short series). Provide more observations than either window, including after time alignment. The velocity derivative uses unit sample spacing. Interpret it as per hour only with hourly sampling. See the [smoothing limitations](../analysis-smoothing-report.md).
- Server defaults are `degr=0`, `eps_L=1e-7`, `eps=0.01`, `n_gaussians=20`, `ndt=2`. Growth fits need enough positive measurements spanning the growth phase. Treat nulls and empty output as missing results.

## Request a plot

```json
{"type":"plot","parameters":{"study":[12],"signal":[5],"plotOptions":{"subplots":"Signal","markers":"Plasmid","plot":"Mean +/- std","normalize":"None"}}}
```

Omit `analysis` for raw measurements. To plot computed results include the same analysis object alongside `plotOptions`. The server selects the plot type. All four options are required.

| Field | Values |
| --- | --- |
| `subplots`, `markers` | `Study`, `Assay`, `Plasmid` (alias `Vector`), `Media`, `Chassis` (alias `Strain`), `Supplement`, `Signal` |
| `plot` | `Mean`, `Mean +/- std`, `All data points` |
| `normalize` | `None`, `Temporal Mean`, `Mean/std`, `Min/Max` |

Use `None` for summary analyses. Avoid normalizing flat signals. For sparse data choose `All data points` on time series. Group by Signal when comparing channels, especially for summaries. Mean time series interpolate on a 0.1 hour grid. Bars use group means and standard deviations. Heatmaps and kymographs scale by their maximum when possible.

Plot progress is nested in `data.progress`. Wait for `{"type":"plot_data","data":{"figure":"..."}}`. An empty string means no figure. Otherwise parse the string as Plotly JSON with `data` and `layout`. The Python client does this for you.

```python
import json
from pathlib import Path

figure = api.plot_json(analysis=analysis, **query)
if figure:
    Path("figure.json").write_text(json.dumps(figure))
    # To get an interactive Plotly Figure directly instead of exporting JSON,
    # use api.plot(analysis=analysis, **query).show()
```

## Upload an instrument file

Use `registry/upload` for **new assays**. Use the measurement socket for existing samples. This process is stateful. Keep one socket open for every step.

1. Send `{"type":"init_upload","data":{"study":12,"name":"Plate B","description":"Demo plate","machine":"FluoPi","temperature":30}}`. The study must be yours.
2. Record `data.assay_id` from `ready_for_file`. The assay already exists at this point.
3. Send one **binary** frame with the raw file bytes. No base64 or JSON envelope.
4. Read `input_requests.data`. Its `dna`, `chemical` and `signal` arrays name the labels to resolve via REST. Confirm ambiguous names with the user.
5. Send IDs in exactly the returned order within each category. For labels `{"dna":["Insert"],"chemical":[],"signal":["GFP"]}`, send e.g. `{"type":"metadata","data":{"dna":[10],"chemical":[],"signal":[5]}}`.
6. Read `progress.data` as a fraction from 0 to 1. Wait for `creation_done`. On `error` read the string `data`. Inspect the assay before retrying. The workflow is not atomic.

### FluoPi JSON

Use UTF-8 bytes. Colony keys are strings in JSON maps. Use the same colony IDs across positions, radii, DNA and fluorescence. Each series must align with `Times`. The uploader uses the first medium and strain for all colonies and creates an Area signal from π times radius squared.

```python
file_data = {
    "Times": [0, 1, 2, 3], "Selected colonies": [1],
    "dnas": {"1": ["Insert"]}, "pos": {"1": [1, 1]},
    "Radius": {"1": [1, 2, 3, 4]},
    "Fluorescence Intensity": {"GFP": {"1": [9, 8, 7, 6]}},
    "media": ["Medium A"], "strain": ["Example strain"]
}
new_id = api.upload(
    dict(study=study_id, name="Plate B", machine="FluoPi",
         description="Synthetic example", temperature=30),
    json.dumps(file_data).encode("utf-8"),
    {"dna": {"Insert": dna_id}, "signal": {"GFP": gfp}, "chemical": {}},
)
print(api.measurements(assay=[new_id])["Signal"])
```

The same `api.upload(assay, file, ids)` method accepts a file path. To resolve
labels dynamically, supply a callable as `ids`. It receives the three label lists and
returns the same category-to-label-to-ID mapping. If the exchange fails after
`ready_for_file`, `flapjack.UploadError.assay_id` identifies the partial import.

### Excel workbooks

These are parser requirements from [registry/upload.py](../../flapjack_api/registry/upload.py). Use an instrument export matching the existing layout. The worked upload above uses FluoPi.

- `HTX Synergy` needs `Data` with the `End Kinetic` marker in column A, signal blocks, a `Time` column, well headers and a final `Results` block.
- `BMG` needs `OD` and `Fluo` with `Well`, `Content`, channel headers and elapsed-time labels like `1h30min`. Map the OD channel to a signal named `OD`.
- Both use `Media`, `Strains`, `DNA` and optionally `Chemicals` sheets. Use 96-well grids in B2:M9, headed in A1. Additional DNA and chemical grids start every ten rows. Use titles matching `Media`, `Strains` and DNA titles containing `DNA`. Supply concentrations in mol/L. Only positive concentrations produce supplements.
- Use the literal text `None` for unused media, absent strains and absent DNA. A blank grid cell can become numeric zero. A media value of `None` skips that well. Separate consortium strains with commas.
