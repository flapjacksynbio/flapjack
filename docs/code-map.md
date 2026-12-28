# Working on Flapjack

Start with the [local Docker guide](../LOCAL_DOCKER.md) and [wire formats](api/index.html.md). The repository has two application roots. Commands below assume the repository root. In the default Compose stack the browser uses port 3000, the API uses 8000, and the API reaches PostgreSQL and Redis via service names.

## Follow a request

| Responsibility | Entry points | What to preserve |
| --- | --- | --- |
| Bootstrap | [ASGI](../flapjack_api/flapjack_api/asgi.py), [HTTP URLs](../flapjack_api/flapjack_api/urls.py), [socket router](../flapjack_api/flapjack_api/routing.py) | HTTP mounts the router at `/api/`. Channels strips the first path segment before dispatching to app-specific routes under `/ws/`. |
| Identity | [Account views](../flapjack_api/accounts/views.py), [socket middleware](../flapjack_api/flapjack_api/channels_middleware.py), [frontend HTTP](../flapjack_frontend/src/api/index.js) and [WebSockets](../flapjack_frontend/src/api/apiWebSocket.js) | HTTP uses DRF JWT authentication. Socket authentication runs at handshake and places the user in the scope. The frontend reads build-time roots. Discovery is available separately. |
| Registry | [Models](../flapjack_api/registry/models.py), [routes](../flapjack_api/registry/urls.py), [views](../flapjack_api/registry/views.py), [permissions](../flapjack_api/registry/permissions.py), [serializers](../flapjack_api/registry/serializers.py) | Querysets bound read visibility. Object permissions check existing instances. Destination validation on serializers covers creates and parent changes. Sample creation has a smaller representation than reads and updates. |
| Bulk transfers | [HTTP views and serializers](../flapjack_api/registry/bulk.py), [tests](../flapjack_api/registry/test_bulk.py) | Export by measurement ID. Lock the destination assay and validate references before creating a batch. |
| Observation queries | [Registry utilities](../flapjack_api/registry/util.py), [consumers](../flapjack_api/registry/consumers.py) | Resolve authorized samples first. Joining strains directly into the measurement table multiplies observations. The separate strain mapping preserves a single consortium label. The chemical merge expands metadata into numbered columns. |
| Instrument import | [Upload UI](../flapjack_frontend/src/Components/Upload/index.js), [metadata](../flapjack_frontend/src/Components/Upload/ExtraInfo.js), [parsers](../flapjack_api/registry/upload.py), [upload consumer](../flapjack_api/registry/consumers.py) | A connection holds the assay ID, file and ordered metadata. Parse labels before resolving IDs. The assay is committed before file parsing. Excel writes per well. FluoPi collects observations before bulk insertion. |
| Analysis | [Consumer](../flapjack_api/analysis/consumers.py), [analysis engine](../flapjack_api/analysis/analysis.py), [inverse method](../flapjack_api/analysis/inverse.py) | Build one Analysis per request. Preload sample context before grouping. Cache controls by assay and medium IDs. Each sample returns a table. Run synchronous ORM work through `database_sync_to_async`. |
| Plotting | [Consumer](../flapjack_api/plot/consumers.py), [normalization](../flapjack_api/analysis/util.py), [plot builders](../flapjack_api/plot/plotting.py) | Plots collect sample tables, optionally normalize, then group into panels and traces. A nested function supplies the result column. The last frame wraps a Plotly JSON string. |
| Browser | [Routes](../flapjack_frontend/src/routes.js), [selection](../flapjack_frontend/src/Components/View/Selection.js), [viewer](../flapjack_frontend/src/Components/View/DataView.js), [render and export](../flapjack_frontend/src/Components/View/Plot.js) | Filters are independent. Restored links resolve before editing. Only the current socket updates the active request. Redux stores each tab's figure. Closing a tab must release its connection. |

## Changing a contract

- For field or relationship changes check [migrations](../flapjack_api/registry/migrations/), both sample serializers, filter and permission paths, manual uploads, the DataFrame field map, Browse and the API contracts. Verify migration of existing records as well as fresh databases.
- For a new analysis check `remove_background`, `Analysis.analysis_funcs`, `set_params`, `plot_properties`, [form options](../flapjack_frontend/src/Components/View/analysisOptions.js) and summary validation in Selection. Test the exact case of each name, the result column, empty inputs and multi-signal data. See [smoothing notes](analysis-smoothing-report.md).
- For transport changes update [OpenAPI](api/openapi.yaml), [AsyncAPI](api/asyncapi.yaml), the [agent guide](api/index.html.md) and [pyFlapjack client](https://github.com/flapjacksynbio/pyflapjack) together. The YAML files are reference contracts in this repository. The running server exposes base URL discovery, without serving these files.

## Verification

Use a disposable stack for the browser test. Its setup registers a user and persists synthetic data. The browser driver runs on the host with Node 20+ and installed Chrome. It uses the default local ports unless `WEB_URL` and `API_URL` are set. Include `/api` in API_URL, without a final slash.

```sh
docker compose exec -T api python manage.py test
docker compose exec -T api python manage.py makemigrations --check --dry-run
docker compose exec -T -e CI=true frontend npm test -- --watchAll=false --runInBand
npm install --prefix /tmp/flapjack-tests playwright@1.66.1
NODE_PATH=/tmp/flapjack-tests/node_modules node flapjack_frontend/e2e/viewer.cjs
```

The browser test exercises sign-in, real WebSockets, analyses, exports and FluoPi upload. Excel parser coverage still needs representative instrument workbooks. For a standalone integration check run the Python snippets in the guide in sequence. The synthetic mean is 70 and the final upload produces four Area and four GFP measurements.
