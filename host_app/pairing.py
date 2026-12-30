"""Verify the certificate printed by the camera before disclosing the one-time code."""
import base64
import hashlib
import hmac
import json
import re
import ssl
from .ai.key_store import _dpapi
from .device import Device, DeviceError
from .preferences import lan_address
from pineacam_app.monitor import board_link


def context(cert):
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=cert)
    return ctx


def parse(text):
    if not isinstance(text,str) or len(text)>180:
        raise ValueError('请选择松果 CAM 的配对二维码。')
    version,ip,name,pin,nonce=text.split('|')
    if (version!='BM1' or not lan_address(ip) or not lan_address(name)
            or not re.fullmatch('[0-9a-f]{64}',pin) or not re.fullmatch('[A-Za-z0-9_-]{32}',nonce)):
        raise ValueError('无效配对码。')
    return lan_address(ip),lan_address(name),pin,nonce


def pair(text):
    ip,name,pin,nonce=parse(text)
    try:
        cert=ssl.get_server_certificate((ip,8843),timeout=4)
        actual=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest()
        if not hmac.compare_digest(actual,pin):
            raise DeviceError('pin','二维码与相机证书不符，已停止连接。',409)
        ctx=context(cert)
        exchange=board_link.client(ctx,'',ip,tls_name=name)
        with exchange('pair',nonce.encode(),timeout=4,stream=True) as res:
            raw=res.read(513)
        if len(raw)>512:raise ValueError()
        key=json.loads(raw)['key']
        if not re.fullmatch('[A-Za-z0-9_-]{43}',key):raise ValueError()
        dev=Device(board_link.client(ctx,key,ip,tls_name=name),ip)
        if not dev.health().get('version'):raise ValueError()
        dev._call('state',timeout=4)
        encrypted=_dpapi(json.dumps([cert,name,key]).encode())
        return dev,base64.b64encode(encrypted).decode()
    except DeviceError:
        raise
    except Exception:
        raise DeviceError('pair','配对未成功，请检查网络，在相机上重新打开配对码后再试。',409) from None


def saved_client(host):
    cfg=board_link.load_config(strict=True)
    if 'qr_credential' not in cfg:
        return None
    try:
        raw=base64.b64decode(cfg['qr_credential'],validate=True)
        cert,name,key=json.loads(_dpapi(raw,decrypt=True))
        if not lan_address(name) or not re.fullmatch('[A-Za-z0-9_-]{43}',key):
            raise ValueError()
        return board_link.client(context(cert),key,host,tls_name=name)
    except Exception:
        raise DeviceError('pair','无法读取本账户的配对凭据，请重新扫码。',409) from None
