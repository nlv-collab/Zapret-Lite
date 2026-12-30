"""Smooth shell for Zapret Lite, Windows 11 / WebView2."""
import ctypes
import os
import sys
import threading
import time
import secrets
from pathlib import Path
from source import zapret_lite as core
from smooth.controller import Controller, APP_VERSION
from smooth import storage, updates

BASE=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
DATA=core.LOCALAPPDATA/'ZapretLiteSmooth'
TOKEN=secrets.token_urlsafe(32)


def page():
    html=(BASE/'interface.html').read_text(encoding='utf8')
    # The pywebview 5.4 JS bridge uses new Function to expose Python methods.
    return (html.replace('data-demo="yes"','data-demo="no"')
            .replace("script-src 'unsafe-inline'", "script-src 'unsafe-inline' 'unsafe-eval'")
            .replace('__SESSION_TOKEN__',TOKEN))


def hide_when_tray_ready(timeout=4.0):
    """Ждёт готовности значка трея и только потом прячет окно."""
    def worker():
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            icon=tray
            if icon is not None and getattr(icon,'visible',False):
                try:
                    window.hide()
                    return
                except Exception:
                    return
            time.sleep(0.05)
        try:
            if not manager.closed.is_set(): window.minimize()
        except Exception:
            pass
    threading.Thread(target=worker,daemon=True,name='ZapretLiteTrayHide').start()


def show_from_tray():
    """Возвращает окно из трея, в том числе если оно было свёрнуто."""
    try: window.restore()
    except Exception: pass
    try: window.show()
    except Exception: pass


def on_minimized():
    """Кнопка сворачивания окна Windows прячет приложение в трей."""
    if manager.closed.is_set(): return
    if tray: hide_when_tray_ready(timeout=1.5)


class Bridge:
    def state(self,token):
        if token!=TOKEN: raise PermissionError()
        return manager.snapshot

    def send(self,token,key,value=None):
        if token!=TOKEN: raise PermissionError()
        if key=='release':
            manager.request_release_check()
            return ''
        if key=='hide':
            if tray: hide_when_tray_ready()
            else: window.minimize()
            return ''
        if key=='folder':
            if value:
                import webview
                paths=window.create_file_dialog(webview.FOLDER_DIALOG)
                if not paths: return ''
                value=paths[0]
            else: value=''
        if key in ('start','stop','auto','cancel','check','theme','mode','motion',
                   'discord','instagram','boost','folder','startup','updates','rollback'):
            manager.submit(key,value)
            return ''
        raise ValueError('Неизвестная команда')


def main():
    global manager, window, tray
    if sys.platform!='win32':
        raise RuntimeError('Для запуска нужна Windows 11')
    root=BASE/'source'
    storage.verify(root)
    core.EMBEDDED_TEMPLATES_DIR=root/'templates'
    if '--selftest' in sys.argv:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            storage.init(Path(tmp))
            for name in core.template_filenames():
                for dc in (False,True):
                    core.build_runtime_args(name, root/'zapret_base',dc)
        print('OK ·',len(core.template_filenames()),'profiles')
        return
    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise RuntimeError('Запустите собранный файл с правами администратора.')
    mutex=core.acquire_single_instance()
    if not mutex: raise RuntimeError('Закройте другую копию Zapret Lite через трей.')
    import webview
    storage.init(DATA)
    manager=Controller(root)
    webview.settings['ALLOW_FILE_URLS']=False
    html=page()
    window=webview.create_window('Zapret Lite • Smooth '+APP_VERSION,html=html,js_api=Bridge(),width=990,height=810,
                                 min_size=(640,620),background_color='#F3F5FA',text_select=True)
    window.events.minimized += on_minimized
    tray=None
    def auto_check():
        msg=updates.check()
        if not manager.closed.is_set():
            manager.submit('_release',msg)

    def ready():
        global tray
        if manager.cfg['updates']:
            threading.Thread(target=auto_check,daemon=True).start()
        if core.TRAY_AVAILABLE:
            try:
                from pystray import Icon, Menu, MenuItem
                from PIL import Image
                tray=Icon('ZapretLiteSmooth',Image.open(root/'app.ico'),'Zapret Lite Smooth '+APP_VERSION,
                          Menu(MenuItem('Открыть',show_from_tray,default=True),
                               MenuItem('Остановить',lambda:manager.submit('stop')),
                               MenuItem('Выход',lambda:window.destroy())))
                tray.run_detached()
            except Exception: tray=None
        if '--autostart' in sys.argv:
            manager.submit('start',manager.cfg['choice'])
            if tray: hide_when_tray_ready()
            else: window.minimize()
    worker=threading.Thread(target=manager.loop,daemon=True,name='ZapretLiteController')
    worker.start()
    try: webview.start(ready,gui='edgechromium',private_mode=True)
    finally:
        manager.close()
        if tray:
            try: tray.stop()
            except Exception: pass
        worker.join(timeout=1)


if __name__=='__main__':
    try: main()
    except Exception as exc:
        if '--selftest' in sys.argv or sys.platform!='win32': raise
        core.show_info_box(str(exc))
        sys.exit(1)
