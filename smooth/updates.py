"""Read-only checks for upstream changes. No remote code is executed."""
import json
import re
import time
import urllib.request
from . import storage
from source import zapret_lite as core

ORIGIN='https://api.github.com/repos/nlv-collab/Zapret-Lite/'
BASE='f449b6150cfb7b94f570e85e3709769a6e1cd765'
APP_VERSION='1.7.14'

def get(path):
    request=urllib.request.Request(ORIGIN+path,headers={'User-Agent':'ZapretLiteSmooth'})
    with urllib.request.urlopen(request,timeout=8) as response:
        return json.loads(response.read(4_000_000))

def check(force=False):
    path=core.APP_DATA/'versions.json'
    cached=storage.read(path,{})
    if not force and isinstance(cached.get('ts'),(float,int)) and 0<=time.time()-cached['ts']<86400:
        return cached.get('message','')
    try:
        tag=get('releases/latest')['tag_name']
        if not re.fullmatch(r'v?[0-9]+(?:\.[0-9]+){1,3}',tag): return 'Неизвестный формат релиза'
        number=tag.lstrip('v')
        msg='Релиз · '+tag
        if number==APP_VERSION:
            msg+=' · установлена последняя версия'
        elif number=='1.7.6':
            msg+=' · базовая версия источника'
        else:
            try:
                changed=set()
                for f in get('compare/'+BASE+'...'+tag)['files']:
                    name=f['filename']
                    if name.startswith('source/templates/'): changed.add('стратегии')
                    elif name.startswith('source/zapret_base/lists/'): changed.add('списки')
                    elif name.startswith('source/zapret_base/'): changed.add('ядро и ресурсы')
                    elif name.endswith('.py'): changed.add('приложение')
                if changed: msg+=' · отличия в компонентах — '+', '.join(sorted(changed))
            except Exception: msg+=' · не удалось сравнить компоненты'
        storage.save(path,{'ts':time.time(),'message':msg})
        return msg
    except Exception: return 'Нет ответа от GitHub'
