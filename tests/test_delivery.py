import unittest
from unittest.mock import patch,Mock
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
        with tempfile.TemporaryDirectory() as folder,patch.object(updates,'get',return_value={'tag_name':'v1.7.12'}) as get:
            storage.init(Path(folder))
            self.assertIn('последняя версия',updates.check())
            self.assertEqual(get.call_count,1)
    def test_repeated_save(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Path(folder)/'a.json'
            for i in [3,4,4]: storage.save(f,{'i':i})
            self.assertEqual(storage.read(f.with_suffix('.bak'),{}),{'i':3})
    def test_asset_change(self):
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            (d/'files.json').write_text('{"file.txt":"bad"}')
            (d/'file.txt').write_text("different")
            with self.assertRaises(RuntimeError): storage.verify(d)
