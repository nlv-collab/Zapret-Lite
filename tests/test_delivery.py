import unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace
import tempfile
from pathlib import Path
import app
from smooth import storage,updates
from source import zapret_lite as core

class Delivery(unittest.TestCase):
    def test_native(self):
        page=app.page()
        self.assertIn('data-demo="no"',page)
        self.assertNotIn('__SESSION_TOKEN__',page)
        self.assertIn(app.TOKEN,page)
        self.assertIn('unsafe-eval',page)
    def test_bridge(self):
        with self.assertRaises(PermissionError): app.Bridge().send('wrong','start','fake')
        with self.assertRaises(PermissionError): app.Bridge().state('wrong')
        with patch.object(app,'manager',Mock(),create=True) as manager:
            app.Bridge().send(app.TOKEN,'check')
            manager.submit.assert_called_once_with('check',None)
            app.Bridge().send(app.TOKEN,'release')
            manager.request_release_check.assert_called_once_with()
            manager.reset_mock()
            app.Bridge().send(app.TOKEN,'clear')
            manager.submit.assert_called_once_with('clear_logs')
        with self.assertRaises(ValueError):
            app.Bridge().send(app.TOKEN,'game',True)
    def test_updates(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(updates,'get',side_effect=[
            {'tag_name':'v1.7.7'},{'files':[{'filename':'source/templates/x.bat'},{'filename':'source/zapret_base/bin/a'}]}]) as get:
            storage.init(Path(folder))
            self.assertIn('стратегии',updates.check())
            self.assertIn('ядро',updates.check())
            self.assertEqual(get.call_count,2)
    def test_updates_latest(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(updates,'get',return_value={'tag_name':'v1.7.16'}) as get:
            storage.init(Path(folder))
            self.assertIn('последняя версия',updates.check())
            self.assertEqual(get.call_count,1)
    def test_repeated_save(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Path(folder)/'a.json'
            for i in [3,4,4]: storage.save(f,{'i':i})
            self.assertEqual(storage.read(f.with_suffix('.bak'),{}),{'i':3})
    def test_window_state(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(app,'DATA',Path(folder)),patch.object(app,'screen_work_area',return_value=(1920,1080)):
            self.assertEqual(app.load_window_state(),(640,700))
            self.assertEqual(app.save_window_state(700,760),(700,760))
            self.assertEqual(app.load_window_state(),(700,760))
            self.assertEqual(app.save_window_state(100,100),(560,520))
            self.assertEqual(app.save_window_state(5000,5000),(1880,1000))
    def test_show_from_tray_restores_offscreen_window(self):
        calls=[]
        class FakeWindow:
            x=-32000; y=-32000; on_top=False
            def restore(self): calls.append('restore')
            def show(self): calls.append('show')
            def resize(self,w,h): calls.append(('resize',w,h))
            def move(self,x,y): calls.append(('move',x,y))
            def __setattr__(self,k,v):
                if k=='on_top': calls.append(('on_top',v))
                object.__setattr__(self,k,v)
        fake=FakeWindow()
        with tempfile.TemporaryDirectory() as folder,patch.object(app,'DATA',Path(folder)),patch.object(app,'screen_work_area',return_value=(1920,1080)),patch.object(app,'window',fake),patch.object(app,'manager',SimpleNamespace(closed=SimpleNamespace(is_set=lambda:False))):
            app.save_window_state(640,700)
            app.show_from_tray()
        self.assertEqual(calls[:2],['restore','show'])
        self.assertIn(('resize',640,700),calls)
        self.assertIn(('move',80,80),calls)
        self.assertFalse(any(isinstance(c,tuple) and c and c[0]=='on_top' for c in calls))
    def test_asset_change(self):
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            (d/'files.json').write_text('{"file.txt":"bad"}')
            (d/'file.txt').write_text("different")
            with self.assertRaises(RuntimeError): storage.verify(d)
