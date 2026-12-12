"""Turn downloaded parquet copies of data.gov.in's daily price data into the cleaned price table.

    ml/.venv/Scripts/python -I ml/import_parquet.py --download      # fetch the pinned files, then import
    ml/.venv/Scripts/python -I ml/import_parquet.py                 # import files already in ml/data/raw/hf-mirror/

The files, their pinned revision and checksums are listed in ml/data_sources.json. It is a third-party
copy of the official dataset and has not been verified against it. Needs pyarrow.
"""
import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

if __package__ in (None, ''):                       # run as a script (python -I ignores the working directory)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ml.common import RAW_DIR, STATE, crop_of, utf8_console   # noqa: E402
from ml.fetch_data import build_table, print_coverage, records_to_rows, save_raw   # noqa: E402

SOURCES = Path(__file__).with_name('data_sources.json')
MIRROR_DIR = RAW_DIR / 'hf-mirror'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def download(sources, log=print):
    MIRROR_DIR.mkdir(parents=True, exist_ok=True)
    for f in sources['files']:
        dest = MIRROR_DIR / f['name']
        if dest.exists() and sha256(dest) == f['sha256']:
            continue
        url = f"https://huggingface.co/datasets/{sources['dataset']}/resolve/{sources['revision']}/{sources['folder']}/{f['name']}"
        log(f"downloading {f['name']} ({f['bytes'] / 1e6:.0f} MB)")
        urllib.request.urlretrieve(url, dest)  # nosec B310


def verified_files(sources):
    for f in sources['files']:
        path = MIRROR_DIR / f['name']
        if not path.exists():
            raise SystemExit(f'{path} is missing. Run with --download.')
        if sha256(path) != f['sha256']:
            raise SystemExit(f'{path.name} does not match the checksum in data_sources.json; delete it and download again.')
        yield path


def maharashtra_rows(path):
    import pyarrow.dataset as ds
    table = ds.dataset(path, format='parquet').to_table(filter=ds.field('State') == STATE)
    wanted = {c for c in table.column('Commodity').unique().to_pylist() if crop_of(c)}
    import pyarrow.compute as pc
    import pyarrow as pa
    table = table.filter(pc.is_in(table.column('Commodity'), value_set=pa.array(sorted(wanted))))
    for batch in table.to_batches(max_chunksize=50_000):
        yield from records_to_rows(batch.to_pylist())


def main(argv=None):
    utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--download', action='store_true', help='fetch any missing files listed in data_sources.json (about 200 MB)')
    args = ap.parse_args(argv)
    sources = json.loads(SOURCES.read_text(encoding='utf-8'))
    if args.download:
        download(sources)
    csvs = []
    for path in verified_files(sources):
        out = RAW_DIR / (path.stem + '.maharashtra.csv')
        rows = list(maharashtra_rows(path))
        save_raw(out, rows)
        print(f'{path.name}: {len(rows)} Maharashtra rows for the five crops')
        csvs.append(out)
    print_coverage(build_table(csvs, log=lambda *_: None))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
