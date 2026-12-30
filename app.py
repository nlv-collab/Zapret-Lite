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
DEFAULT_WINDOW_WIDTH=640
DEFAULT_WINDOW_HEIGHT=700
MIN_WINDOW_WIDTH=560
MIN_WINDOW_HEIGHT=520
WINDOW_STATE_FILE='window.json'
window=None
manager=None
tray=None


class _WorkRect(ctypes.Structure):
    _fields_=[('left',ctypes.c_long),('top',ctypes.c_long),('right',ctypes.c_long),('bottom',ctypes.c_long)]


def screen_work_area():
    try:
        rect=_WorkRect()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030,0,ctypes.byref(rect),0) and rect.right>rect.left and rect.bottom>rect.top:
            return rect.right-rect.left, rect.bottom-rect.top
    except Exception:
        pass
    return 1920,1080


def clamp_window_size(width,height,work=None):
    try: width=int(width)
    except (TypeError,ValueError): width=DEFAULT_WINDOW_WIDTH
    try: height=int(height)
    except (TypeError,ValueError): height=DEFAULT_WINDOW_HEIGHT
    work=work or screen_work_area()
    max_w=max(MIN_WINDOW_WIDTH,int(work[0])-40)
    max_h=max(MIN_WINDOW_HEIGHT,int(work[1])-80)
    return max(MIN_WINDOW_WIDTH,min(width,max_w)),max(MIN_WINDOW_HEIGHT,min(height,max_h))


def load_window_state():
    data=storage.read(DATA/WINDOW_STATE_FILE,{})
    if not isinstance(data,dict): data={}
    return clamp_window_size(data.get('width',DEFAULT_WINDOW_WIDTH),data.get('height',DEFAULT_WINDOW_HEIGHT))


def save_window_state(width,height):
    w,h=clamp_window_size(width,height)
    try: storage.save(DATA/WINDOW_STATE_FILE,{'width':w,'height':h})
    except OSError: pass
    return w,h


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
                    try: window.restore()
                    except Exception: pass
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
    if manager.closed.is_set(): return
    try: window.restore()
    except Exception: pass
    try: window.show()
    except Exception: pass
    work_w,work_h=screen_work_area()
    try:
        x,y=window.x,window.y
        if x<0 or y<0 or x+120>work_w or y+80>work_h:
            w,h=load_window_state()
            try: window.resize(w,h)
            except Exception: pass
            try: window.move(80,80)
            except Exception: pass
    except Exception:
        pass
    try:
        window.on_top=True
        window.on_top=False
    except Exception:
        pass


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
        if key=='clear':
            manager.submit('clear_logs')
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
    win_w,win_h=load_window_state()
    last_size={'width':win_w,'height':win_h}
    resize_job={'timer':None}
    manager=Controller(root)
    webview.settings['ALLOW_FILE_URLS']=False
    html=page()
    window=webview.create_window('Zapret Lite • Smooth '+APP_VERSION,html=html,js_api=Bridge(),width=win_w,height=win_h,
                                 min_size=(MIN_WINDOW_WIDTH,MIN_WINDOW_HEIGHT),background_color='#F9FAFB',text_select=True)
    window.events.minimized += on_minimized

    def on_resized(width,height):
        w,h=clamp_window_size(width,height)
        last_size['width'],last_size['height']=w,h
        old=resize_job.get('timer')
        if old:
            try: old.cancel()
            except Exception: pass
        timer=threading.Timer(0.35,lambda: save_window_state(last_size['width'],last_size['height']))
        timer.daemon=True
        resize_job['timer']=timer
        timer.start()

    window.events.resized += on_resized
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
        job=resize_job.get('timer')
        if job:
            try: job.cancel()
            except Exception: pass
        try: save_window_state(last_size['width'],last_size['height'])
        except Exception: pass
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
