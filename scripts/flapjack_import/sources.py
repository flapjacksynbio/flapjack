"""Immutable local archives, checksum-pinned downloads and shared API options."""
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


def save(path, payload):
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError(f"Existing {path} differs. Use another --output-dir.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(payload)
    Path(tmp.name).replace(path)


def fetch(url, digest, cache=None, source=None):
    local = source or (cache if cache and cache.exists() else None)
    if local:
        data = local.read_bytes()
    else:
        with urlopen(url, timeout=60) as stream:
            data = stream.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch for {local or url}. Check source or cache.")
    if cache:
        save(cache, data)
    return data


def api_options(parser, batch_size=1000):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="local preview only (default)")
    mode.add_argument("--commit", action="store_true", help="create or resume private studies")
    parser.add_argument("--fill-missing-sequences", action="store_true",
                        help="on commit, fill null DNA sequences in an otherwise matching import")
    parser.add_argument("--session", action="store_true", help="use saved pyFlapjack session")
    parser.add_argument("--batch-size", type=int, default=batch_size, help="readings per POST (1–5000)")
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 5000:
        parser.error("--batch-size must be between 1 and 5000")
    return args


def client(args):
    from flapjack import Flapjack
    api = Flapjack.from_session() if args.session else Flapjack.from_env()
    print(f"Importing to {api.http_url_base} as {api.user_info()['username']}", flush=True)
    return api
