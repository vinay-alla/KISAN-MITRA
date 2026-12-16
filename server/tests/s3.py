"""A local stand-in for S3 (moto's server) for tests that store pictures and documents. Real boto3 calls go over HTTP to it, so
the same code path runs as against a real bucket. Needs the development packages (requirements-dev.txt)."""
import io
import logging
import unittest

try:
    import boto3
    from moto.server import ThreadedMotoServer
    from PIL import Image
    AVAILABLE = True
except ImportError:          # the packages are optional for everything that does not store files
    AVAILABLE = False

needs_storage = unittest.skipUnless(AVAILABLE, 'needs boto3, Pillow and moto (requirements.txt, requirements-dev.txt)')
BUCKET = 'km-test'


class StandInS3:
    def start(self):
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        self.server = ThreadedMotoServer(ip_address='127.0.0.1', port=0, verbose=False)
        self.server.start()
        self.port = self.server.get_host_and_port()[1]
        self.client().create_bucket(Bucket=BUCKET)
        return self

    def client(self):
        return boto3.client('s3', endpoint_url=f'http://127.0.0.1:{self.port}', aws_access_key_id='test', aws_secret_access_key='test', region_name='us-east-1')

    def config(self):
        return {'s3_endpoint': f'http://127.0.0.1:{self.port}', 's3_bucket': BUCKET, 's3_access_key': 'test', 's3_secret_key': 'test', 's3_region': 'us-east-1'}

    def keys(self):
        return sorted(o['Key'] for o in self.client().list_objects_v2(Bucket=BUCKET).get('Contents', []))

    def stop(self):
        self.server.stop()


def picture(width=300, height=200, fmt='JPEG', mode='RGB', exif=False, colour=(200, 40, 40)):
    """The bytes of a picture. With exif=True it carries a camera make, a GPS position and "rotate by 90 degrees"."""
    img = Image.new(mode, (width, height), colour if mode == 'RGB' else (colour + (128,)))
    out = io.BytesIO()
    if exif and fmt == 'JPEG':
        tags = Image.Exif()
        tags[0x010F] = 'TestCamera'        # make
        tags[0x0112] = 6                   # orientation: rotated 90 degrees
        tags[0x8825] = {1: 'N', 2: (17.0, 22.0, 30.0), 3: 'E', 4: (78.0, 29.0, 0.0)}      # GPS: where the photo was taken
        img.save(out, fmt, exif=tags)
    else:
        img.save(out, fmt)
    return out.getvalue()


def data_url(raw, mime='image/jpeg'):
    import base64
    return f'data:{mime};base64,' + base64.b64encode(raw).decode()
