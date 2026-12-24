"""Object storage for photos and documents.

A file is one object in an S3-compatible bucket (Amazon S3, or anything that speaks the same API) and one row in `files`.
The rows that use it (a lot's photo, a chat picture, a KYC document) hold the file's id. Without a bucket and keys
(`KM_S3_*`) nothing here is used and the old behaviour stays: pictures as data URLs in their rows, documents in the row.

* Pictures are re-encoded as JPEG, turned upright, cut to at most `image_max_edge` pixels on the longest side and stripped of
  every piece of metadata (camera, place, time). What is stored is never the bytes that were sent.
* A picture is shown through a short-lived signed address, `api/files/<id>?e=<expiry>&s=<signature>`, made when the server
  describes the lot or message that holds it. A KYC document never gets one: only its owner and an admin can fetch it, as before.
* A file nothing refers to for `file_orphan_minutes` (an upload whose request failed, a replaced photo, a removed document) is
  deleted with its object by `clean_files`; so is an object in the bucket with no row. `migrate_files` moves pictures and
  documents stored the old way into the bucket, a batch at a time, and can be run again at any time.
"""
import hashlib
import io
import re
import secrets
import time

from .util import ApiError, bad, now_ms

DATA_URL = re.compile(r'^data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)$')
MAX_PIXELS = 40_000_000          # larger than any phone camera; guards against a small file that unpacks to gigabytes
MAX_UPLOAD = 6_000_000           # bytes a picture may be before it is shrunk
SERVABLE = ('lot_photo', 'chat_image', 'crop_thumbnail')       # kinds that may be shown through a signed address


class StorageError(Exception):
    """The bucket could not be reached or refused the request."""


class MissingObject(StorageError):
    pass


class S3Backend:
    def __init__(self, cfg):
        import boto3
        from botocore.config import Config as BotoConfig
        self.bucket = cfg.s3_bucket
        self._errors = None
        self.client = boto3.client(
            's3', endpoint_url=cfg.s3_endpoint or None, region_name=cfg.s3_region,
            aws_access_key_id=cfg.s3_access_key, aws_secret_access_key=cfg.s3_secret_key,
            config=BotoConfig(signature_version='s3v4', retries={'max_attempts': 2, 'mode': 'standard'}, connect_timeout=3, read_timeout=10,
                              s3={'addressing_style': 'path' if cfg.s3_endpoint else 'auto'}))

    def _wrap(self, e):
        from botocore.exceptions import ClientError
        if isinstance(e, ClientError) and e.response.get('Error', {}).get('Code') in ('NoSuchKey', '404', 'NotFound'):
            return MissingObject(str(e))
        return StorageError(f'{type(e).__name__}: {e}')

    def put(self, key, data, content_type):
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        except Exception as e:
            raise self._wrap(e) from e

    def get(self, key):
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)['Body'].read()
        except Exception as e:
            raise self._wrap(e) from e

    def delete(self, key):
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except Exception as e:
            raise self._wrap(e) from e

    def keys(self, limit=10_000):
        """(key, last modified as epoch milliseconds) for up to `limit` objects."""
        out, token = [], None
        try:
            while len(out) < limit:
                page = self.client.list_objects_v2(Bucket=self.bucket, **({'ContinuationToken': token} if token else {}))
                out += [(o['Key'], int(o['LastModified'].timestamp() * 1000)) for o in page.get('Contents', [])]
                if not page.get('IsTruncated'):
                    break
                token = page['NextContinuationToken']
        except Exception as e:
            raise self._wrap(e) from e
        return out[:limit]

    def ping(self):
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except Exception as e:
            raise self._wrap(e) from e


# ------------------------------------------------------------------ pictures

KNOWN_BUT_REFUSED = (b'GIF8', b'BM', b'II*\x00', b'MM\x00*')      # GIF, BMP, TIFF (both byte orders): say which formats are welcome


def process_image(data: bytes, max_edge: int, quality: int = 82):
    """Returns (jpeg bytes, width, height) for any JPEG, PNG or WebP picture, or raises ApiError 415/422 for anything else."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    if not data or len(data) > MAX_UPLOAD:
        raise ApiError(413, 'image_too_large', 'That picture is too large. Try a smaller one.')
    try:
        if data.startswith(KNOWN_BUT_REFUSED):
            raise ApiError(415, 'unsupported_image', 'Send a JPEG, PNG or WebP picture.')
        img = Image.open(io.BytesIO(data), formats=('JPEG', 'PNG', 'WEBP'))      # no other parser ever sees an upload
        if img.width * img.height > MAX_PIXELS:
            raise ApiError(413, 'image_too_large', 'That picture has too many pixels. Try a smaller one.')
        img.load()
    except ApiError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise ApiError(422, 'invalid_image', 'That file is not a readable picture.')
    img = ImageOps.exif_transpose(img)
    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
        rgba = img.convert('RGBA')
        flat = Image.new('RGB', rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.split()[-1])
        img = flat
    else:
        img = img.convert('RGB')
    img.thumbnail((max_edge, max_edge), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=quality, optimize=True)      # no exif=, no icc_profile=: nothing else is written
    return out.getvalue(), img.width, img.height


def data_url_bytes(value):
    """The bytes inside an image data URL, or None when `value` is not one."""
    import base64
    m = DATA_URL.match(value) if isinstance(value, str) else None
    if not m:
        return None
    try:
        return base64.b64decode(m.group(2), validate=True)
    except ValueError:
        return None


class FileStore:
    def __init__(self, cfg, signer, backend=None):
        self.cfg = cfg
        self.signer = signer
        self.backend = backend or S3Backend(cfg)

    # -- writing -------------------------------------------------------------
    def save(self, conn, owner_id, kind, data, content_type, width=None, height=None):
        """Stores bytes and writes their `files` row in the caller's transaction. Returns the new id."""
        file_id = secrets.token_urlsafe(16)
        key = f'{kind}/{file_id}'
        try:
            self.backend.put(key, data, content_type)
        except StorageError:
            raise ApiError(503, 'storage_unavailable', 'Photos and documents cannot be saved right now. Try again in a minute.')
        conn.execute('INSERT INTO files(id, owner_id, kind, storage_key, content_type, size, sha256, width, height, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                     (file_id, owner_id, kind, key, content_type, len(data), hashlib.sha256(data).hexdigest(), width, height, now_ms()))
        return file_id

    def save_picture(self, conn, owner_id, kind, data, max_edge=None):
        jpeg, w, h = process_image(data, max_edge or self.cfg.image_max_edge)
        return self.save(conn, owner_id, kind, jpeg, 'image/jpeg', w, h)

    def save_data_url(self, conn, owner_id, kind, value, max_edge=None):
        data = data_url_bytes(value)
        if data is None:
            raise bad('That is not a picture this server can read (a JPEG, PNG or WebP data URL).', 'invalid_image')
        return self.save_picture(conn, owner_id, kind, data, max_edge)

    # -- reading -------------------------------------------------------------
    def read(self, db, file_id):
        """(row, bytes) for a file, or None when there is no such file."""
        row = db.one('SELECT * FROM files WHERE id = ?', (file_id,))
        if not row:
            return None
        try:
            return row, self.backend.get(row['storage_key'])
        except MissingObject:
            return None
        except StorageError:
            raise ApiError(503, 'storage_unavailable', 'Photos and documents cannot be read right now. Try again in a minute.')

    def url(self, file_id):
        """The address a browser may fetch this picture from for the next hour or so. Stable within a time slot, so it caches."""
        ttl = self.cfg.file_url_ttl_s
        expires = (int(time.time()) // ttl + 2) * ttl
        return f'api/files/{file_id}?e={expires}&s={self._sig(file_id, expires)}'

    def _sig(self, file_id, expires):
        return self.signer.derive(f'file|{file_id}|{expires}')[:32]

    def check(self, file_id, expires, signature):
        try:
            return int(expires) > time.time() and secrets.compare_digest(self._sig(file_id, int(expires)), str(signature))
        except (TypeError, ValueError):
            return False

    # -- removing ------------------------------------------------------------
    def remove_objects(self, keys):
        """Deletes objects whose rows are already gone. A failure is left for `clean` to find: the object has no row."""
        for key in keys:
            try:
                self.backend.delete(key)
            except StorageError:
                pass

    def remove(self, db, file_ids):
        """Deletes these files' rows and objects at once (a KYC document the owner removed, an account that was closed)."""
        for file_id in file_ids:
            row = db.one('SELECT storage_key FROM files WHERE id = ?', (file_id,))
            if not row:
                continue
            try:
                self.backend.delete(row['storage_key'])
            except MissingObject:
                pass
            db.write('DELETE FROM files WHERE id = ?', (file_id,))


# ------------------------------------------------------------------ what refers to a file

REFERENCES = (('lots', 'photo_file_id'), ('chat_messages', 'image_file_id'), ('crop_checks', 'thumbnail_file_id'), ('kyc_documents', 'file_id'))
UNUSED = ' AND '.join(f'NOT EXISTS (SELECT 1 FROM {t} x WHERE x.{c} = f.id)' for t, c in REFERENCES)


def url_for(app, file_id):
    return app.files.url(file_id) if app.files and file_id else None


def clean(app, limit=500):
    """Deletes files nothing refers to (after `file_orphan_minutes`) and bucket objects with no row. Returns (rows, objects) removed."""
    store = app.files
    if not store:
        return 0, 0
    cutoff = now_ms() - app.cfg.file_orphan_minutes * 60_000
    rows = app.db.all(f'SELECT f.id, f.storage_key FROM files f WHERE f.created_at < ? AND {UNUSED} ORDER BY f.created_at LIMIT ?', (cutoff, limit))
    removed = 0
    for r in rows:
        try:
            store.backend.delete(r['storage_key'])
        except MissingObject:
            pass
        except StorageError:
            continue
        removed += app.db.write(f'DELETE FROM files f WHERE f.id = ? AND {UNUSED}', (r['id'],)).rowcount      # still unused a moment later
    stray = 0
    listed = [(k, t) for k, t in store.backend.keys() if t < cutoff]
    for i in range(0, len(listed), 200):
        chunk = listed[i:i + 200]
        known = {r['storage_key'] for r in app.db.all(f"SELECT storage_key FROM files WHERE storage_key IN ({','.join('?' * len(chunk))})", [k for k, _ in chunk])}
        for key, _ in chunk:
            if key not in known:
                try:
                    store.backend.delete(key)
                    stray += 1
                except StorageError:
                    pass
    return removed, stray


def migrate(app, budget_s=50, batch=100):
    """Moves pictures and documents that were stored in their rows into the bucket. Safe to run again, and to run while the
    server is answering requests: a row is only changed if it still has the old value. Returns how many of each moved."""
    store = app.files
    counts = {'lots': 0, 'chat_messages': 0, 'crop_checks': 0, 'kyc_documents': 0, 'unreadable': 0}
    if not store:
        return counts
    deadline = time.time() + budget_s
    plans = (
        ('lots', 'photo', 'photo_file_id', 'lot_photo', 'user_id'),
        ('chat_messages', 'image', 'image_file_id', 'chat_image', 'sender_id'),
        ('crop_checks', 'thumbnail', 'thumbnail_file_id', 'crop_thumbnail', 'user_id'),
    )
    for table, old, new, kind, owner in plans:
        while time.time() < deadline:
            rows = app.db.all(f'SELECT id, {old} AS value, {owner} AS owner FROM {table} WHERE {old} IS NOT NULL AND {new} IS NULL ORDER BY id LIMIT ?', (batch,))
            if not rows:
                break
            for r in rows:
                data = data_url_bytes(r['value'])
                with app.db.transaction() as c:
                    file_id = None
                    if data is not None:
                        try:
                            file_id = store.save_picture(c, r['owner'], kind, data)
                        except ApiError:
                            file_id = None          # not a readable picture: it cannot be shown today either, so it is cleared
                    done = c.execute(f'UPDATE {table} SET {new} = ?, {old} = NULL WHERE id = ? AND {new} IS NULL AND {old} = ?', (file_id, r['id'], r['value'])).rowcount
                    counts[table if file_id else 'unreadable'] += done
    while time.time() < deadline:
        rows = app.db.all('SELECT id, user_id, content_type, data FROM kyc_documents WHERE data IS NOT NULL AND file_id IS NULL ORDER BY id LIMIT ?', (batch,))
        if not rows:
            break
        for r in rows:
            raw = bytes(r['data'])
            with app.db.transaction() as c:
                file_id = store.save(c, r['user_id'], 'kyc_document', raw, r['content_type'])
                counts['kyc_documents'] += c.execute('UPDATE kyc_documents SET file_id = ?, data = NULL WHERE id = ? AND file_id IS NULL AND data IS NOT NULL', (file_id, r['id'])).rowcount
    return counts


def main(argv=None):
    """python -m server.files --migrate | --clean"""
    import argparse
    from .app import App
    from .config import Config
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--migrate', action='store_true', help='move pictures and documents stored in database rows into the bucket')
    ap.add_argument('--clean', action='store_true', help='delete files nothing refers to')
    args = ap.parse_args(argv)
    app = App(Config(), role='worker')
    if not app.files:
        raise SystemExit('Object storage is not set up (KM_S3_BUCKET, KM_S3_ACCESS_KEY, KM_S3_SECRET_KEY).')
    try:
        if args.migrate:
            print('moved:', migrate(app, budget_s=3600))
        if args.clean:
            print('removed (rows, strays):', clean(app))
    finally:
        app.close()


if __name__ == '__main__':
    main()
