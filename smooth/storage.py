import os
import json
import time
import hashlib
from pathlib import Path
from source import zapret_lite as core

def init(folder):
    core.APP_DATA=folder
    core.CONFIG_PATH=folder/'settings.json'
    core.RUNTIME_DIR=folder/'runtime'
    core.LOG_DIR=folder/'logs'
    core.app_data_dirs()
    for path in core.LOG_DIR.glob('*.log'):
        if path.stat().st_mtime < time.time()-14*86400:
            try: path.unlink()
            except OSError: pass

def read(path, default):
    for p in (path,path.with_suffix('.bak')):
        try:
            value=json.loads(p.read_text(encoding='utf8'))
            if type(value) is type(default):
                return value
        except (ValueError,OSError): pass
    return default

def save(path,data):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
    if path.exists():
        try:
            old=path.read_bytes()
            if json.loads(old)==data:
                temp.unlink()
                return
            if isinstance(json.loads(old),type(data)):
                backup=path.with_suffix('.bak.tmp')
                backup.write_bytes(old)
                os.replace(backup,path.with_suffix('.bak'))
        except ValueError: pass
    os.replace(temp,path)

def verify(base):
    manifest=json.loads((base/'files.json').read_text(encoding='utf8'))
    for name,digest in manifest.items():
        p=base/name
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:
            raise RuntimeError('Изменён или отсутствует файл '+name)
