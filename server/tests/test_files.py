"""Object storage: pictures and documents in a bucket (a local S3 stand-in), their addresses, cleanup and migration."""
import base64
import io
import json
import time
import unittest
import urllib.error
import urllib.request

from server import files
from server.tests.helpers import ApiTestCase
from server.tests.s3 import StandInS3, data_url, needs_storage, picture
from server.util import ApiError, now_ms

if True:          # the picture library is only needed when the tests below run
    try:
        from PIL import Image
    except ImportError:
        Image = None


def fetch(base, address, expect=200):
    """GET an address with no credentials at all; returns (status, bytes, headers)."""
    try:
        with urllib.request.urlopen(f'{base}/{address}', timeout=10) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


@needs_storage
class Processing(unittest.TestCase):
    def test_metadata_is_removed_and_the_picture_is_turned_upright(self):
        raw = picture(300, 200, exif=True)
        self.assertTrue(Image.open(io.BytesIO(raw)).getexif().get(0x8825), 'the test picture should carry a GPS position')
        out, w, h = files.process_image(raw, 1280)
        img = Image.open(io.BytesIO(out))
        self.assertEqual((len(img.getexif()), img.format), (0, 'JPEG'))
        self.assertNotIn(b'TestCamera', out)
        self.assertEqual((w, h), (200, 300))          # orientation 6 means "rotate": the stored picture is already upright

    def test_a_large_picture_is_shrunk_to_the_longest_edge(self):
        out, w, h = files.process_image(picture(3000, 1500), 1280)
        self.assertEqual((w, h), (1280, 640))
        self.assertLess(len(out), 200_000)

    def test_a_png_with_transparency_becomes_a_flat_jpeg(self):
        out, w, h = files.process_image(picture(40, 40, 'PNG', 'RGBA'), 1280)
        self.assertEqual(Image.open(io.BytesIO(out)).mode, 'RGB')

    def test_what_is_not_a_picture_is_refused(self):
        for junk in (b'', b'hello world', b'\xff\xd8\xff' + b'\x00' * 50, b'%PDF-1.4 not an image', picture()[:60]):
            with self.assertRaises(ApiError, msg=junk[:20]) as e:
                files.process_image(junk, 1280)
            self.assertIn(e.exception.status, (413, 422))

    def test_a_small_file_that_unpacks_to_a_huge_picture_is_refused(self):
        bomb = io.BytesIO()
        Image.new('1', (7000, 7000)).save(bomb, 'PNG')        # a few KB on the wire, 49 million pixels once opened
        with self.assertRaises(ApiError) as e:
            files.process_image(bomb.getvalue(), 1280)
        self.assertEqual(e.exception.status, 413)

    def test_a_gif_is_refused(self):
        gif = io.BytesIO()
        Image.new('P', (10, 10)).save(gif, 'GIF')
        with self.assertRaises(ApiError) as e:
            files.process_image(gif.getvalue(), 1280)
        self.assertEqual(e.exception.status, 415)

    def test_other_formats_never_reach_their_parser(self):
        """Pillow can read dozens of formats, and each parser is another chance of a hole. An upload meets only the three we accept."""
        from PIL import Image, TiffImagePlugin
        tiff = io.BytesIO()
        Image.new('I', (4, 4)).save(tiff, 'TIFF')
        with unittest.mock.patch.object(TiffImagePlugin.TiffImageFile, '_open', side_effect=AssertionError('the TIFF parser was called')):
            with self.assertRaises(ApiError) as e:
                files.process_image(tiff.getvalue(), 1280)
        self.assertEqual(e.exception.status, 415)


@needs_storage
class StorageCase(ApiTestCase):
    @classmethod
    def setUpClass(cls):
        cls.s3 = StandInS3().start()
        cls.cfg_overrides = {**cls.cfg_overrides, **cls.s3.config()}
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.s3.stop()

    @property
    def app(self):
        return self.httpd.app

    def farmer_lot(self, photo=None, **extra):
        token, user, _ = self.register('farmer')
        body = {'crop': 'Onion', 'quantity': 30, 'grade': 'Grade A', 'location': 'Nashik', **extra}
        if photo:
            body['photo'] = photo
        return token, user, self.ok('POST', '/api/lots', body, token, 201)['lot']


@needs_storage
class Pictures(StorageCase):
    def test_health_says_storage_is_on(self):
        self.assertTrue(self.ok('GET', '/api/health')['features']['storage'])

    def test_a_lot_photo_is_stored_re_encoded_and_shown_through_a_signed_address(self):
        token, _, lot = self.farmer_lot(data_url(picture(1600, 900, exif=True)))
        address = lot['userPhoto']
        self.assertTrue(address.startswith('api/files/') and '?e=' in address and '&s=' in address, address)
        row = self.app.db.one('SELECT photo, photo_file_id FROM lots WHERE id = ?', (lot['id'],))
        self.assertIsNone(row['photo'])
        self.assertTrue(row['photo_file_id'])
        status, body, headers = fetch(self.base, address)            # no cookie, no token
        self.assertEqual((status, headers['Content-Type']), (200, 'image/jpeg'))
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertIn('private', headers['Cache-Control'])
        img = Image.open(io.BytesIO(body))
        self.assertEqual((max(img.size), len(img.getexif())), (1280, 0))
        self.assertEqual(len(self.s3.keys()) >= 1, True)

    def test_other_users_see_the_photo_in_the_market_and_it_loads(self):
        _, _, lot = self.farmer_lot(data_url(picture()))
        buyer, _, _ = self.register('buyer', company='Photo Traders')
        listed = [l for l in self.ok('GET', '/api/market/lots', token=buyer)['lots'] if l['farmerLotId'] == lot['id']]
        self.assertEqual(len(listed), 1)
        self.assertEqual(fetch(self.base, listed[0]['userPhoto'])[0], 200)

    def test_a_tampered_expired_or_unknown_address_gets_nothing(self):
        _, _, lot = self.farmer_lot(data_url(picture()))
        address = lot['userPhoto']
        file_id = address.split('?')[0].rsplit('/', 1)[1]
        bad_sig = address[:-4] + ('aaaa' if not address.endswith('aaaa') else 'bbbb')
        self.assertEqual(fetch(self.base, bad_sig)[0], 404)
        self.assertEqual(fetch(self.base, f'api/files/{file_id}')[0], 404)                                    # no proof at all
        self.assertEqual(fetch(self.base, f'api/files/{file_id}?e=1&s={self.app.files._sig(file_id, 1)}')[0], 404)      # properly signed, long expired
        later = int(time.time()) + 7200
        self.assertEqual(fetch(self.base, f'api/files/{file_id}?e={later}&s={self.app.files._sig(file_id, later - 1)}')[0], 404)   # expiry changed
        self.assertEqual(fetch(self.base, f'api/files/nosuchfile?e={later}&s={self.app.files._sig("nosuchfile", later)}')[0], 404)

    def test_the_same_address_is_given_within_a_time_slot(self):
        _, _, lot = self.farmer_lot(data_url(picture()))
        self.assertEqual(self.app.files.url('abc'), self.app.files.url('abc'))

    def test_editing_a_lot_with_the_address_it_was_sent_changes_nothing_and_a_new_picture_replaces_it(self):
        token, _, lot = self.farmer_lot(data_url(picture()))
        first = self.app.db.one('SELECT photo_file_id FROM lots WHERE id = ?', (lot['id'],))['photo_file_id']
        again = self.ok('PATCH', f"/api/lots/{lot['id']}", {'quantity': 31, 'photo': lot['userPhoto']}, token)['lot']
        self.assertEqual(self.app.db.one('SELECT photo_file_id FROM lots WHERE id = ?', (lot['id'],))['photo_file_id'], first)
        self.assertEqual(again['quantity'], 31)
        replaced = self.ok('PATCH', f"/api/lots/{lot['id']}", {'photo': data_url(picture(50, 50, colour=(0, 0, 255)))}, token)['lot']
        second = self.app.db.one('SELECT photo_file_id FROM lots WHERE id = ?', (lot['id'],))['photo_file_id']
        self.assertNotEqual(first, second)
        self.assertEqual(fetch(self.base, replaced['userPhoto'])[0], 200)

    def test_a_bad_photo_is_refused_and_leaves_nothing_behind(self):
        token, _, _ = self.farmer_lot()
        before = (self.app.db.one('SELECT COUNT(*) AS n FROM files')['n'], len(self.s3.keys()))
        junk = 'data:image/jpeg;base64,' + base64.b64encode(b'not a picture at all').decode()
        self.err('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A', 'photo': junk}, token, status=422, code='invalid_image')
        self.assertEqual((self.app.db.one('SELECT COUNT(*) AS n FROM files')['n'], len(self.s3.keys())), before)

    def test_when_the_bucket_is_down_the_lot_is_not_created(self):
        token, _, _ = self.farmer_lot()
        count = self.app.db.one('SELECT COUNT(*) AS n FROM lots')['n']
        original = self.app.files.backend.put
        def broken(*a, **k):
            raise files.StorageError('connection refused')
        self.app.files.backend.put = broken
        try:
            self.err('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A', 'photo': data_url(picture())}, token, status=503, code='storage_unavailable')
        finally:
            self.app.files.backend.put = original
        self.assertEqual(self.app.db.one('SELECT COUNT(*) AS n FROM lots')['n'], count)

    def test_a_chat_picture_is_stored_and_delivered_as_an_address(self):
        farmer, _, lot = self.farmer_lot()
        buyer, _, _ = self.register('buyer', company='Chat Photo Traders')
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 1500, 'quantity': 30}, buyer, 201)['offer']
        cid = self.ok('POST', '/api/chats', {'offerId': offer['id']}, buyer, 201)['chat']['id']
        sent = self.ok('POST', f'/api/chats/{cid}/messages', {'clientId': 'MSG-photo-001', 'image': data_url(picture(800, 600, exif=True))}, buyer, 201)['message']
        self.assertTrue(sent['image'].startswith('api/files/'))
        row = self.app.db.one('SELECT image, image_file_id FROM chat_messages WHERE client_id = ?', ('MSG-photo-001',))
        self.assertEqual((row['image'], bool(row['image_file_id'])), (None, True))
        got = self.ok('GET', f'/api/chats/{cid}', token=farmer)['messages'][0]
        self.assertEqual(fetch(self.base, got['image'])[0], 200)
        self.assertTrue(self.ok('GET', '/api/chats', token=farmer)['chats'][0]['last']['image'])
        self.ok('POST', f'/api/chats/{cid}/messages', {'clientId': 'MSG-photo-001', 'image': data_url(picture())}, buyer, 200)      # a retry sends nothing twice

    def test_a_crop_health_thumbnail_is_stored_small(self):
        farmer, _, _ = self.register('farmer')
        made = self.ok('POST', '/api/crop-health', {'crop': 'Tomato', 'image': data_url(picture(600, 400)), 'thumbnail': data_url(picture(400, 400))}, farmer, 201)['check']
        self.assertTrue(made['thumbnail'].startswith('api/files/'))
        status, body, _ = fetch(self.base, made['thumbnail'])
        self.assertEqual((status, max(Image.open(io.BytesIO(body)).size)), (200, 160))
        self.assertEqual(self.ok('GET', '/api/crop-health', token=farmer)['checks'][0]['thumbnail'][:10], 'api/files/')


@needs_storage
class Documents(StorageCase):
    def attach(self, token, raw, kind='pan', status=201, name='pan.jpg'):
        return self.ok('POST', '/api/kyc/documents', {'kind': kind, 'filename': name, 'data': base64.b64encode(raw).decode()}, token, status)

    def buyer(self):
        token, user, _ = self.register('buyer', company='Doc Traders')
        return token, user

    def test_a_document_photo_loses_its_location_but_stays_readable(self):
        token, _ = self.buyer()
        meta = self.attach(token, picture(1200, 800, exif=True))['document']
        row = self.app.db.one('SELECT data, file_id FROM kyc_documents WHERE id = ?', (meta['id'],))
        self.assertIsNone(row['data'])
        self.assertTrue(row['file_id'])
        got = self.ok('GET', f"/api/kyc/documents/{meta['id']}", token=token)
        stored = base64.b64decode(got['data'])
        self.assertEqual(len(Image.open(io.BytesIO(stored)).getexif()), 0)
        self.assertEqual((got['document']['contentType'], got['document']['size']), ('image/jpeg', len(stored)))

    def test_a_pdf_is_kept_exactly_as_sent(self):
        token, _ = self.buyer()
        pdf = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF'
        meta = self.attach(token, pdf, 'gstin', name='gst.pdf')['document']
        self.assertEqual(base64.b64decode(self.ok('GET', f"/api/kyc/documents/{meta['id']}", token=token)['data']), pdf)

    def test_a_document_is_never_served_through_a_picture_address(self):
        token, _ = self.buyer()
        meta = self.attach(token, picture())['document']
        file_id = self.app.db.one('SELECT file_id FROM kyc_documents WHERE id = ?', (meta['id'],))['file_id']
        later = int(time.time()) + 3000
        self.assertEqual(fetch(self.base, f'api/files/{file_id}?e={later}&s={self.app.files._sig(file_id, later)}')[0], 404)

    def test_removing_a_document_removes_its_object_at_once(self):
        token, _ = self.buyer()
        meta = self.attach(token, picture())['document']
        key = self.app.db.one('SELECT f.storage_key FROM kyc_documents d JOIN files f ON f.id = d.file_id WHERE d.id = ?', (meta['id'],))['storage_key']
        self.assertIn(key, self.s3.keys())
        self.ok('DELETE', f"/api/kyc/documents/{meta['id']}", token=token)
        self.assertNotIn(key, self.s3.keys())
        self.assertIsNone(self.app.db.one('SELECT 1 FROM files WHERE storage_key = ?', (key,)))

    def test_deleting_the_account_removes_the_documents_from_the_bucket(self):
        token, _ = self.buyer()
        meta = self.attach(token, picture())['document']
        key = self.app.db.one('SELECT f.storage_key FROM kyc_documents d JOIN files f ON f.id = d.file_id WHERE d.id = ?', (meta['id'],))['storage_key']
        self.ok('DELETE', '/api/me', {'password': 'secret1'}, token)
        self.assertNotIn(key, self.s3.keys())

    def test_an_admin_reads_a_stored_document_and_it_is_audited(self):
        token, user = self.buyer()
        meta = self.attach(token, picture())['document']
        s, got, _ = self.call('GET', f"/api/admin/kyc/documents/{meta['id']}", headers={'X-Admin-Key': 'test-admin'})
        self.assertEqual(s, 200)
        self.assertTrue(base64.b64decode(got['data']).startswith(b'\xff\xd8'))
        self.assertTrue(self.app.db.one("SELECT 1 FROM admin_audit WHERE entity = 'kyc_document' ORDER BY id DESC LIMIT 1"))


@needs_storage
class CleanupAndMigration(StorageCase):
    def setUp(self):
        self.app.cfg.file_orphan_minutes = 0

    def tearDown(self):
        self.app.cfg.file_orphan_minutes = 60

    def make_file(self, owner, age_minutes=0):
        with self.app.db.transaction() as c:
            file_id = self.app.files.save_picture(c, owner, 'lot_photo', picture())
            c.execute('UPDATE files SET created_at = ? WHERE id = ?', (now_ms() - age_minutes * 60_000, file_id))
        return file_id

    def test_an_unattached_file_is_removed_with_its_object_and_an_attached_one_stays(self):
        token, user, lot = self.farmer_lot(data_url(picture()))
        attached = self.app.db.one('SELECT photo_file_id FROM lots WHERE id = ?', (lot['id'],))['photo_file_id']
        stray = self.make_file(user['id'])
        key = self.app.db.one('SELECT storage_key FROM files WHERE id = ?', (stray,))['storage_key']
        time.sleep(0.01)
        rows, objects = files.clean(self.app)
        self.assertGreaterEqual(rows, 1)
        self.assertIsNone(self.app.db.one('SELECT 1 FROM files WHERE id = ?', (stray,)))
        self.assertNotIn(key, self.s3.keys())
        self.assertTrue(self.app.db.one('SELECT 1 FROM files WHERE id = ?', (attached,)))
        self.assertEqual(fetch(self.base, lot['userPhoto'])[0], 200)

    def test_a_file_younger_than_the_window_is_left_alone(self):
        self.app.cfg.file_orphan_minutes = 60
        _, user, _ = self.farmer_lot()
        fresh = self.make_file(user['id'])
        files.clean(self.app)
        self.assertTrue(self.app.db.one('SELECT 1 FROM files WHERE id = ?', (fresh,)))

    def test_an_object_with_no_row_is_removed(self):
        self.s3.client().put_object(Bucket='km-test', Key='lot_photo/orphan-without-a-row', Body=b'x')
        time.sleep(1.1)           # the stand-in reports whole seconds
        files.clean(self.app)
        self.assertNotIn('lot_photo/orphan-without-a-row', self.s3.keys())

    def test_old_pictures_and_documents_move_to_the_bucket_and_keep_working(self):
        db = self.app.db
        farmer, fuser, lot = self.farmer_lot()
        buyer, buser, _ = self.register('buyer', company='Migrate Traders')
        legacy = data_url(picture(900, 600, exif=True))
        db.write('UPDATE lots SET photo = ? WHERE id = ?', (legacy, lot['id']))
        offer = self.ok('POST', '/api/offers', {'lotId': lot['id'], 'farmerLotId': lot['id'], 'price': 1500, 'quantity': 30}, buyer, 201)['offer']
        cid = self.ok('POST', '/api/chats', {'offerId': offer['id']}, buyer, 201)['chat']['id']
        self.ok('POST', f'/api/chats/{cid}/messages', {'clientId': 'MSG-mig-0001', 'body': 'hi'}, buyer, 201)
        db.write("UPDATE chat_messages SET image = ? WHERE client_id = 'MSG-mig-0001'", (legacy,))
        check = self.ok('POST', '/api/crop-health', {'crop': 'Tomato', 'image': legacy, 'thumbnail': legacy}, farmer, 201)['check']
        db.write('UPDATE crop_checks SET thumbnail = ?, thumbnail_file_id = NULL WHERE id = ?', (legacy, check['id']))
        db.write("UPDATE lots SET photo = 'data:image/jpeg;base64,bm90IGEgcGljdHVyZQ==' WHERE id IN (SELECT id FROM lots WHERE user_id = ? LIMIT 1) AND id != ?", (buser['id'], lot['id']))
        pdf = b'%PDF-1.4 legacy'
        db.write("INSERT INTO kyc_documents(user_id, kind, filename, content_type, size, sha256, data, uploaded_at) VALUES (?,?,?,?,?,?,?,?)",
                 (buser['id'], 'pan', 'old.pdf', 'application/pdf', len(pdf), 'x' * 64, pdf, now_ms()))
        # (before moving, the API still shows the data URL)
        self.assertEqual(self.ok('GET', f"/api/lots/{lot['id']}", token=farmer)['lot']['userPhoto'], legacy)
        moved = files.migrate(self.app)
        self.assertEqual((moved['lots'], moved['chat_messages'], moved['crop_checks'], moved['kyc_documents']), (1, 1, 1, 1))
        row = db.one('SELECT photo, photo_file_id FROM lots WHERE id = ?', (lot['id'],))
        self.assertEqual((row['photo'], bool(row['photo_file_id'])), (None, True))
        shown = self.ok('GET', f"/api/lots/{lot['id']}", token=farmer)['lot']['userPhoto']
        status, body, _ = fetch(self.base, shown)
        self.assertEqual((status, len(Image.open(io.BytesIO(body)).getexif())), (200, 0))
        self.assertTrue(self.ok('GET', f'/api/chats/{cid}', token=farmer)['messages'][-1]['image'].startswith('api/files/'))
        self.assertTrue(self.ok('GET', '/api/crop-health', token=farmer)['checks'][0]['thumbnail'].startswith('api/files/'))
        docs = self.ok('GET', '/api/kyc/documents', token=buyer)['documents']
        old = [d for d in docs if d['filename'] == 'old.pdf'][0]
        self.assertEqual(base64.b64decode(self.ok('GET', f"/api/kyc/documents/{old['id']}", token=buyer)['data']), pdf)
        self.assertEqual(sum(files.migrate(self.app)[k] for k in ('lots', 'chat_messages', 'crop_checks', 'kyc_documents')), 0)      # nothing left to move

    def test_an_unreadable_old_picture_is_cleared_and_counted_apart(self):
        farmer, _, lot = self.farmer_lot()
        self.app.db.write("UPDATE lots SET photo = 'data:image/jpeg;base64,bm90IGEgcGljdHVyZQ==' WHERE id = ?", (lot['id'],))
        moved = files.migrate(self.app)
        self.assertEqual((moved['lots'], moved['unreadable']), (0, 1))
        self.assertIsNone(self.app.db.one('SELECT photo FROM lots WHERE id = ?', (lot['id'],))['photo'])


class WithoutStorage(ApiTestCase):
    def test_nothing_changes_when_no_bucket_is_set_up(self):
        token, _, _ = self.register('farmer')
        photo = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'0' * 20).decode()
        lot = self.ok('POST', '/api/lots', {'crop': 'Onion', 'quantity': 5, 'grade': 'Grade A', 'photo': photo}, token, 201)['lot']
        self.assertEqual(lot['userPhoto'], photo)
        self.assertFalse(self.ok('GET', '/api/health')['features']['storage'])
        self.assertEqual(self.call('GET', '/api/files/abc?e=1&s=2')[0], 404)
        self.assertEqual(files.clean(self.httpd.app), (0, 0))


if __name__ == '__main__':
    unittest.main()
