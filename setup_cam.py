"""Provision a new MaixCAM2 via trusted SSH. No device credentials leave the board."""
import base64
import hashlib
import io
import ipaddress
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import tempfile
import zipfile

ROOT = Path('/root/babymind-b-1218')
APPS = Path('/maixapp/apps')
STOCK = Path('/root/models/yolo11n_pose.mud')
FONT = Path('/maixapp/share/font/SourceHanSansCN-Regular.otf')
HASHES = {
    'b.axmodel': 'acf70c21d1f4176a90aaa18af4375860d1e5708ba5f91315ad2a8f9c8438579d',
    'b.mud': 'e252ebc98f8940458efa63054a217f8d0b43f65d91b4b9b18506ed516f569d31',
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def lan(value):
    address = ipaddress.IPv4Address(value)
    require(any(address in ipaddress.ip_network(n) for n in
                ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')), 'Use the LAN IPv4 address')
    return str(address)


def credentials(data, ip, openssl='openssl'):
    ip = lan(ip)
    # A per-board SAN is required by pairing.py and Python TLS verification.
    config = data / 'request.cnf'
    config.write_text('[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n'
                      '[dn]\nCN=BabyMind\n[ext]\nsubjectAltName=IP:' + ip +
                      '\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n'
                      'extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n',
                      encoding='ascii')
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-sha256', '-nodes',
                    '-days', '825', '-config', 'request.cnf', '-keyout', 'key.pem',
                    '-out', 'cert.pem'], cwd=data, check=True, timeout=60, capture_output=True)
    config.unlink()
    (data / 'token').write_text(secrets.token_hex(32), encoding='ascii')
    for name in ('key.pem', 'token'):
        (data / name).chmod(0o600)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(str(data/'cert.pem'), str(data/'key.pem'))
    require(('IP Address', ip) in ssl._ssl._test_decode_cert(str(data/'cert.pem'))['subjectAltName'],
            'TLS address mismatch')


def check_target(apps, root):
    registry = apps/'app.info'
    dest = apps/'babymind'
    require(registry.is_file() and not registry.is_symlink(), 'Missing Maix app registry')
    before = registry.read_bytes()
    require(not os.path.lexists(root) and not os.path.lexists(dest) and
            not re.search(rb'(?mi)^\s*\[babymind\]', before),
            'BabyMind already exists. Refusing to overwrite app, data or credentials.')
    return before


def unpack(raw, stage, files):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        require(sorted(archive.namelist()) == sorted(files), 'Wrong app package')
        for name in files:
            require(Path(name).name == name and name not in ('.', '..'), 'Invalid package member')
            body = archive.read(name)
            if name.endswith('.py'):
                compile(body, name, 'exec')
            (stage/name).write_bytes(body)
    version = re.search(r'(?m)^version: ([0-9]+\.[0-9]+\.[0-9]+)$',
                        (stage/'app.yaml').read_text(encoding='utf8'))
    require(version, 'Missing CAM version')
    return version.group(1)


def install(apps, root, ip, raw, files, models, probe, openssl='openssl'):
    before = check_target(apps, root)
    registry, dest = apps/'app.info', apps/'babymind'
    with tempfile.TemporaryDirectory(dir=apps) as a, tempfile.TemporaryDirectory(dir=root.parent) as b:
        stage, state = Path(a)/'babymind', Path(b)/'state'
        stage.mkdir(mode=0o755)
        state.mkdir(mode=0o700)
        data = state/'monitor'
        data.mkdir(mode=0o700)
        version = unpack(raw, stage, files)
        if models:
            require(set(models) == set(HASHES), 'Incomplete model')
            (state/'640').mkdir()
            for name, digest in HASHES.items():
                require(hashlib.sha256(models[name]).hexdigest() == digest, 'Model checksum: '+name)
                (state/'640'/name).write_bytes(models[name])
            model = state/'640/b.mud'
        else:
            (data/'use-stock').touch()
            model = STOCK
        probe(model, stage)
        credentials(data, ip, openssl)
        (state/'app.info.before').write_bytes(before)
        entry = ('\n[babymind]\nname=BabyMind\nname[zh]=宝宝看护\nversion='+version+
                 '\nicon=icon.png\nauthor=BabyMind\ndesc=Local activity monitor for PineaCAM\n'
                 'desc[zh]=本地姿态分析与活动记录\nexec=main.py\n\n').encode()
        updated = Path(a)/'app.info'
        updated.write_bytes(before+entry)
        shutil.copymode(registry, updated)
        require(check_target(apps, root) == before, 'Registry changed. Retry.')
        state.rename(root)
        try:
            stage.rename(dest)
            try:
                updated.replace(registry)
            except BaseException:
                dest.rename(stage)
                raise
        except BaseException:
            root.rename(state)
            raise
    print('Installed BabyMind', version, '- open it from the Maix launcher.')


def probe_model(path, stage):
    from maix import nn
    from PIL import Image
    for name in ('icon.png', 'panel.png', 'rocking.png'):
        with Image.open(stage/name) as im:
            im.verify()
    model = nn.YOLO11(model=str(path), dual_buff=False)
    size = (model.input_width(), model.input_height())
    require(size == ((640, 480) if path == STOCK else (640, 640)), 'Unexpected pose input')
    print('Pose model loaded:', size)


def verify(ip):
    """Read only the paired service health. Keep the token and TLS connection on board."""
    import http.client
    import json
    import socket
    data = ROOT/'monitor'
    cert = str(data/'cert.pem')
    names = ssl._ssl._test_decode_cert(cert)['subjectAltName']
    name = next(value for key, value in names if key == 'IP Address')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=cert)
    connection = http.client.HTTPSConnection(ip, 8843, context=context, timeout=6)
    with socket.create_connection((ip, 8843), timeout=6) as sock:
        with context.wrap_socket(sock, server_hostname=name) as tls:
            connection.sock = tls
            token = (data/'token').read_text().strip()
            connection.request('GET', '/health', headers={'Authorization': 'Bearer '+token})
            response = connection.getresponse()
            require(response.status == 200, 'Health request rejected')
            status = json.loads(response.read(4096))
            require(status.get('version') and status.get('fps', 0) > 0, 'No frames yet; retry in 10 s')
            print('CAM', status['version'], 'FPS', status['fps'])


def board(action, ip, stock, files, payload, digest):
    if action == 'verify':
        verify(ip)
        return
    import fcntl
    import sys
    require(sys.version_info >= (3, 9), 'Need Python 3.9 or newer')
    import sqlite3
    from maix import camera, display, touchscreen, image, app, nn, audio
    from PIL import ImageFont
    import time
    require(abs(time.time()-payload['time']) < 300, 'Synchronize board and PC clocks first')
    require(os.geteuid() == 0, 'Root access required')
    require(os.access(APPS, os.W_OK) and os.access(ROOT.parent, os.W_OK), 'Read-only filesystem')
    for directory in (APPS, ROOT.parent):
        require(shutil.disk_usage(directory).free > 150*1024**2, 'Need 150 MiB free')
    require(shutil.which('openssl'), 'Install OpenSSL CLI on board')
    from PIL import Image
    require(hasattr(Image, 'Resampling'), 'Pillow >= 9.1 required')
    ImageFont.truetype(str(FONT), 20)
    require(not stock or STOCK.is_file(), 'Missing stock yolo11n_pose.mud')
    with open(APPS/'app.info', 'rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_target(APPS, ROOT)
        if action == 'check':
            print('Preflight OK. Model, TLS and archive will be tested during install.')
            return
        raw = base64.b64decode(payload['app'])
        require(hashlib.sha256(raw).hexdigest() == digest, 'Transfer mismatch')
        models = {n: base64.b64decode(payload[n]) for n in HASHES} if not stock else {}
        install(APPS, ROOT, ip, raw, files, models, probe_model)
        os.sync()


# Local CLI
def main():
    import argparse
    import sys
    import time
    from pineacam_app.babymind.deploy import FILES, package
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('check', 'install', 'verify'))
    parser.add_argument('ip', type=lan)
    parser.add_argument('--stock', action='store_true', help='Use factory 640x480 model')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    payload = {}
    raw = b''
    if args.action == 'install':
        subprocess.run([sys.executable, '-X', 'utf8', str(root/'pineacam_app/babymind/package_cam.py')],
                       cwd=root, check=True)
        raw = package()
        payload['app'] = base64.b64encode(raw).decode()
        if not args.stock:
            for name, expected in HASHES.items():
                blob = (root/'assets/pose'/name).read_bytes()
                require(hashlib.sha256(blob).hexdigest() == expected, 'Wrong model: '+name)
                payload[name] = base64.b64encode(blob).decode()
    payload['time'] = int(time.time())
    script = Path(__file__).read_text(encoding='utf8').split('# Local CLI')[0]
    script += 'board' + repr((args.action, args.ip, args.stock, FILES, payload, hashlib.sha256(raw).hexdigest()))
    subprocess.run(['ssh', '-T', '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes',
                    '-o', 'ConnectTimeout=10', 'root@'+args.ip, 'python3 -B -'],
                   input=script.encode(), check=True, timeout=180)


if __name__ == '__main__':
    main()
