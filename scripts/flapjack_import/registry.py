"""Shared idempotent pyFlapjack registry and measurement writes."""


def ensure(api, model, *, name, fill_missing_sequences=False, **fields):
    """Resolve a unique record, including a POST whose response was lost."""
    filters = {"name": name}
    if model == "study":
        filters["is_owner"] = True
    elif model == "assay":
        filters["study"] = fields["study"]
    elif model == "supplement":
        filters["chemical"] = fields["chemical"]
    matches = []
    for item in api.pages(model, **filters):
        if item["name"] != name or (model == "study" and not item["is_owner"]):
            continue
        # Reusable objects may also be visible through other users' studies.
        if model in ("signal", "media", "chemical"):
            if item["description"].splitlines()[:1] != fields["description"].splitlines()[:1]:
                continue
        if model == "vector" and not set(item["dnas"]).intersection(fields["dnas"]):
            continue
        matches.append(item)
    if len(matches) > 1:
        raise ValueError(f"Ambiguous {model} {name!r}. Resolve duplicates before resuming.")
    if not matches:
        created = api.insert(model, name=name, **fields)
        if model == "dna" and ("sequence" not in created or created["sequence"] != fields["sequence"]):
            raise ValueError(f"Server did not preserve the DNA sequence for {name}")
        return created["id"]
    item = matches[0]
    for key, expected in fields.items():
        if key not in item:
            raise ValueError(f"Server does not expose {model}.{key}")
        actual = item[key]
        if model == "dna" and key == "sequence":
            if expected is None:
                # Unknown in the source. Preserve any sequence already on the server.
                continue
            if actual is None and fill_missing_sequences:
                updated = api.rest("PATCH", f"dna/{item['id']}", sequence=expected)
                if updated.get("sequence") != expected:
                    raise ValueError(f"Server did not preserve the DNA sequence for {name}")
                continue
        if key == "dnas":
            actual, expected = sorted(actual), sorted(expected)
        if actual != expected:
            raise ValueError(f"Existing {model} {name!r} has different {key}. "
                             "Check the source and original import settings.")
    return item["id"]


def sync_rows(api, assay, pending, metadata, batch_size):
    """Verify remote readings and upload missing rows, consuming pending."""
    total = len(pending)
    after = 0
    samples = {}
    while after is not None:
        page = api.rest("GET", "bulk_export", assay=assay, after=after, limit=5000)
        for item in page["results"]:
            pos = item["row"], item["col"]
            key = (*pos, item["signal_id"], item["time"])
            if item["assay_id"] != assay or key not in pending:
                raise ValueError(f"Assay {assay}: unexpected or duplicate measurement {key}")
            if (pending.pop(key) != item["value"]
                    or samples.setdefault(pos, item["sample_id"]) != item["sample_id"]
                    or any(item[k] != v for k, v in metadata[pos].items())):
                raise ValueError(f"Assay {assay}: conflicting value or sample metadata at {key}")
        after = page["next_after"]

    print(f"Assay {assay}: {total - len(pending)} verified, {len(pending)} to upload", flush=True)
    batch = []
    for index, ((row, col, signal, time), value) in enumerate(pending.items(), 1):
        batch.append(dict(row=row, col=col, signal_id=signal, time=time,
                          value=value, **metadata[row, col]))
        if len(batch) == batch_size or index == len(pending):
            result = api.bulk_import(assay, batch, batch_size=batch_size)
            if result["measurements_created"] != len(batch):
                raise RuntimeError(f"Unexpected import count for assay {assay}. Rerun to reconcile.")
            batch = []
    return len(pending)


def upload(api, plan, batch_size=1000, *, fill_missing_sequences=False):
    """Resolve a validated Dataset and reconcile one complete assay at a time."""
    plan.validate()
    if not 1 <= batch_size <= 5000:
        raise ValueError("Invalid batch size")
    if plan.sequences:
        # DRF exposes the create serializer through OPTIONS. Older servers may
        # silently discard a sequence in a POST, leaving an unusable partial study.
        fields = api.rest("OPTIONS", "dna").get("actions", {}).get("POST")
        if fields is not None and ("sequence" not in fields or fields["sequence"].get("read_only")):
            raise ValueError("The destination API lacks writable dna.sequence support")
    study = ensure(api, "study", name=plan.name, public=False, description=plan.description,
                   **({"doi": plan.doi} if plan.doi else {}))
    print(f"Study {study}: {plan.name}", flush=True)
    tag = f"[{plan.namespace} #{study}]"
    parts = {n: ensure(api, "dna", name=f"{n} {tag}", sequence=s,
                       fill_missing_sequences=fill_missing_sequences)
             for n, s in plan.sequences.items()}
    vectors = {n: ensure(api, "vector", name=n, dnas=[parts[p] for p in refs])
               for n, refs in plan.vectors.items()}
    signals = {n: ensure(api, "signal", name=n, description=f"{tag}\n{desc}", color=color)
               for n, (color, desc) in plan.signals.items()}
    strains = {n: ensure(api, "strain", name=f"{n} {tag}", description=desc)
               for n, desc in plan.strains.items()}
    media = {n: ensure(api, "media", name=n, description=f"{tag}\n{desc}")
             for n, desc in plan.media.items()}
    chemicals = {n: ensure(api, "chemical", name=n, description=f"{tag}\n{desc}")
                 for n, desc in plan.chemicals.items()}
    supplements = {n: ensure(api, "supplement", name=n, chemical=chemicals[chem],
                             concentration=concentration)
                   for n, (chem, concentration) in plan.supplements.items()}
    added = 0
    for block in plan.assays:
        assay = ensure(api, "assay", study=study, name=block.name, machine=block.machine,
                       temperature=block.temperature, description=block.description)
        metadata, pending = {}, {}
        for pos, sample in block.samples.items():
            metadata[pos] = dict(vector_id=vectors.get(sample.vector), media_id=media.get(sample.media),
                                 strain_ids=sorted(strains[n] for n in sample.strains),
                                 supplement_ids=sorted(supplements[n] for n in sample.supplements))
            for signal, time, value in sample.readings:
                pending[(*pos, signals[signal], time)] = value
        added += sync_rows(api, assay, pending, metadata, batch_size)
    print(f"Study {study} complete. Added {added} measurements.")
    return added
