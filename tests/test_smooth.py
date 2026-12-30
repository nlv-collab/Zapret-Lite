import os
import time
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch, Mock
from types import SimpleNamespace
from smooth import monitor as mon, storage, startup
from smooth.controller import Controller
from source import zapret_lite as core

ROOT=Path(__file__).resolve().parents[1]/'source'
def result(y='ok',t='ok'):
    return {k:dict(status=v,ms=5,detail='check') for k,v in zip(mon.SERVICES,(y,t))}

class ProbeTests(unittest.TestCase):
    def test_independent(self):
        p=mon.Policy()
        for row in (result('fail'),result('ok','fail'),result('fail')):
            self.assertEqual(p.observe(row,'auto')[1],[])
        self.assertEqual(p.failures,{'YouTube':1,'Twitch':0})

    def test_modes(self):
        for mode,limit in [('auto',3),('stable',5)]:
            p=mon.Policy()
            for _ in range(limit-1): self.assertFalse(p.observe(result('ok','fail'),mode)[1])
            self.assertEqual(p.observe(result('ok','fail'),mode)[1],['Twitch'])
            self.assertFalse(p.observe(result('ok','unknown'),mode)[1])
            self.assertEqual(p.failures['Twitch'],limit)
            self.assertFalse(p.observe(result('ok','fail'),'manual')[1])

    def test_slow_interval(self):
        p=mon.Policy()
        p.since-=601
        self.assertEqual(p.observe(result(),'stable')[0],300)
        self.assertEqual(p.observe(result('fail'),'stable')[0],30)

    def test_missing_tokens(self):
        with patch.object(core,'_http_post_json',return_value={'ok':True,'body':b'{"data":{}}'}):
            self.assertEqual(mon.twitch()[0],'unknown')

    def test_http_status(self):
        for status,expected in [(204,'ok'),(200,'unknown'),(429,'unknown'),(0,'fail')]:
            with patch.object(core,'http_get',return_value={'status':status,'error':''}):
                self.assertEqual(mon.youtube()[0],expected)

    def test_service_isolation(self):
        errors=[]
        with patch.object(mon,'youtube',side_effect=TimeoutError('slow')),patch.object(mon,'twitch',return_value=('ok','test')):
            r=mon.check(on_error=lambda name,exc:errors.append((name,type(exc).__name__)))
            self.assertEqual(r['Twitch']['status'],'ok')
            self.assertEqual(r['YouTube']['status'],'unknown')
            self.assertEqual(errors,[('YouTube','TimeoutError')])

    def test_probe_cancelled_before_start(self):
        import threading
        event=threading.Event(); event.set()
        with patch.object(mon,'youtube') as youtube:
            self.assertEqual(mon.check(cancel=event),{})
            youtube.assert_not_called()

    def test_instagram_diagnostic_optional(self):
        with patch.object(mon,'youtube',return_value=('ok','yt')),patch.object(mon,'twitch',return_value=('ok','tw')):
            with patch.object(core,'http_get',return_value={'ok':True,'status':200,'error':''}) as get:
                r=mon.check(discord=False,instagram=True)
                self.assertIn('Instagram',r)
                self.assertNotIn('Discord',r)
                self.assertEqual(get.call_args.args[0],'https://www.instagram.com/')

    def test_history(self):
        rows=[[0,'A','ok','ok'],[90,'A','unknown','ok'],[91,'A','fail','ok']]
        self.assertEqual(mon.stats(rows,'A',86410,1)['YouTube'],[0,1])
        self.assertLess(mon.rank(rows,'A',100),mon.rank([[90,'B','ok','ok']],'B',100))

    def test_other_networks(self):
        with patch.object(core,'http_ok',side_effect=lambda u,timeout:'microsoft' in u):
            self.assertTrue(mon.network())

    def test_integrity(self):
        storage.verify(ROOT)
        self.assertEqual(len(core.template_filenames()),24)

    def test_only_own_process(self):
        e=core.WinwsEngine(ROOT)
        e.proc=Mock()
        p=e.proc
        p.poll.return_value=None
        with patch.object(core.subprocess,'run') as run:
            e.stop()
            p.terminate.assert_called_once()
            run.assert_not_called()

    def test_backups(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Path(folder)/'a.json'
            storage.save(f,{'a':1})
            storage.save(f,{'a':2})
            f.write_text('{')
            self.assertEqual(storage.read(f,{}),{'a':1})

class Fake:
    def __init__(self):
        self.starts=[]
        self.live=False
    def start(self,n,*args):
        self.starts.append(n)
        self.proc=SimpleNamespace(pid=len(self.starts))
        self.live=True
    def stop(self): self.live=False
    def is_running(self): return self.live
    def exit_code(self): return 4

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        storage.init(Path(self.tmp.name))
        for name,value in [('smooth.startup.autostart_enabled',False),('smooth.monitor.network',True)]:
            p=patch(name,return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.e=Fake()
        self.c=Controller(ROOT,self.e)
        self.addCleanup(self.cleanup)
        self.c.abort.wait=lambda n:self.c.abort.is_set()
        self.old=self.c.cfg['choice']
        self.c.start(self.old)
    def cleanup(self):
        self.c.close()
        for handler in self.c.logger.handlers[:]:
            handler.close()
            self.c.logger.removeHandler(handler)
    def test_offline(self):
        with patch.object(mon,'network',return_value=False):
            self.c.select(['YouTube'])
        self.assertEqual(self.e.starts,[self.old])
        self.assertTrue(self.e.live)
    def test_recheck(self):
        with patch.object(mon,'check',return_value=result()):
            self.c.select(['Twitch'])
        self.assertEqual(self.e.starts,[self.old])
    def test_different_failure(self):
        with patch.object(mon,'check',return_value=result('fail')):
            self.c.select(['Twitch'])
        self.assertEqual(self.e.starts,[self.old])
    def test_keep_pid(self):
        with patch.object(mon,'check',side_effect=[result('fail'),result()]):
            self.c.select(['YouTube'])
        self.assertEqual(len(self.e.starts),2)
        self.assertEqual(self.c.cfg['last'],self.e.starts[-1])
        self.assertTrue(self.e.live)
    def test_rollback(self):
        with patch.object(mon,'check',return_value=result('fail')):
            self.c.select(['YouTube'])
        self.assertEqual(self.e.starts[-1],self.old)
        self.assertEqual(len(self.e.starts),5)
        self.assertEqual(self.c.cfg['last'],'')
    def test_cancel(self):
        def probe(*a,**kw):
            if len(self.e.starts)>1:self.c.abort.set()
            return result('fail')
        with patch.object(mon,'check',side_effect=probe):
            self.c.select(['YouTube'])
        self.assertEqual(self.c.running,self.old)
        self.assertEqual(len(self.e.starts),3)
    def test_crash_limit(self):
        for _ in range(4):
            self.e.stop()
            self.c.tick()
        self.assertEqual(len(self.e.starts),4)
        self.assertFalse(self.e.live)
    def test_no_deadlock_pause(self):
        self.c.due=0
        with patch.object(core,'_tasklist_has',return_value=['deadlock.exe']),patch.object(mon,'check',return_value=result()) as check:
            self.c.tick()
            check.assert_called_once()
        self.assertFalse(hasattr(self.c,'games'))
    def test_manual(self):
        self.c.command('mode','manual')
        with patch.object(mon,'check',return_value=result('fail')):
            for i in range(6):
                self.c.due=0
                self.c.tick()
        self.assertEqual(len(self.e.starts),1)
    def test_game_removed(self):
        self.c.command('stop',None)
        with self.assertRaises(ValueError): self.c.command('mode','game')
        with self.assertRaises(ValueError): self.c.command('game',True)
    def test_settings_rollback(self):
        self.c.command('stop',None)
        self.c.command('mode','auto')
        self.c.command('rollback',None)
        self.assertEqual(self.c.cfg['mode'],'stable')
    def test_migrates_game_mode(self):
        storage.save(core.CONFIG_PATH,{'mode':'game','game':False})
        other=Controller(ROOT,Fake())
        self.addCleanup(other.close)
        self.addCleanup(self._close_handlers,other)
        self.assertEqual(other.cfg['mode'],'manual')
        saved=storage.read(core.CONFIG_PATH,{})
        self.assertEqual(saved['mode'],'manual')
        self.assertNotIn('game',saved)
    def _close_handlers(self,controller):
        for handler in controller.logger.handlers[:]:
            handler.close()
            controller.logger.removeHandler(handler)
    def test_unknown_initial_is_explicit(self):
        self.c.command('stop',None)
        with patch.object(mon,'network',return_value=True),patch.object(mon,'check',return_value=result('unknown','unknown')):
            self.c.select()
        self.assertTrue(self.e.live)
        self.assertEqual(self.c.unverified,self.c.running)
        self.assertEqual(self.c.snapshot['unverified'],self.c.running)
        self.assertIn('не подтверждён',' '.join(self.c.logs))
        self.c.due=0
        with patch.object(mon,'check',return_value=result()):
            self.c.tick()
        self.assertEqual(self.c.unverified,'')
    def test_history_saved_not_on_every_probe(self):
        with patch.object(mon,'check',return_value=result()),patch.object(storage,'save',wraps=storage.save) as save:
            self.c.probe()
            self.c.probe()
            hist=[call for call in save.call_args_list if call.args[0]==self.c.histpath]
            self.assertEqual(len(hist),1)
            self.c.history_due=0
            self.c.probe()
            hist=[call for call in save.call_args_list if call.args[0]==self.c.histpath]
            self.assertEqual(len(hist),2)
    def test_release_check_is_async(self):
        with patch('smooth.controller.updates.check',return_value='Релиз · v1.7.8') as check:
            self.c.request_release_check()
            key,value=self.c.q.get(timeout=2)
        self.assertEqual((key,value),('_release','Релиз · v1.7.8'))
        check.assert_called_once_with(force=True)
    def test_clear_logs_keeps_files(self):
        self.c.log('Тестовая запись')
        self.assertTrue(self.c.logs)
        self.c.command('clear_logs',None)
        self.assertEqual(self.c.logs,[])
        self.assertTrue((core.LOG_DIR/'smooth.log').exists())
    def test_close_through_worker(self):
        import threading
        other=Controller(ROOT,Fake())
        self.addCleanup(self._close_handlers,other)
        worker=threading.Thread(target=other.loop,daemon=True)
        worker.start()
        other.start(other.cfg['choice'])
        other.close()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(other.engine.live)
        self.assertTrue(other.done.is_set())

    def test_validation(self):
        self.c.command('stop',None)
        self.c.command('boost','https://example.org/a example.org')
        self.assertEqual(self.c.cfg['boost'],['example.org'])
        with self.assertRaises(ValueError): self.c.command('start','../outside')
        with self.assertRaises(ValueError): self.c.command('boost','invalid')

if __name__=='__main__': unittest.main()


class AutostartTests(unittest.TestCase):
    def test_current_task_not_rewritten(self):
        with patch.object(startup,'autostart_enabled',return_value=True),patch.object(startup,'autostart_is_current',return_value=True),patch.object(startup,'set_autostart') as setter:
            self.assertEqual(startup.reconcile_autostart(),(True,''))
            setter.assert_not_called()

    def test_stale_task_is_updated(self):
        with patch.object(startup,'autostart_enabled',return_value=True),patch.object(startup,'autostart_is_current',side_effect=[False,True]),patch.object(startup,'set_autostart',return_value=(True,'')) as setter:
            ok,msg=startup.reconcile_autostart()
            self.assertTrue(ok)
            self.assertIn('обновлена',msg)
            setter.assert_called_once_with(True)

    def test_stale_task_failure_is_reported(self):
        with patch.object(startup,'autostart_enabled',return_value=True),patch.object(startup,'autostart_is_current',return_value=False),patch.object(startup,'set_autostart',return_value=(False,'нет прав')):
            ok,msg=startup.reconcile_autostart()
            self.assertFalse(ok)
            self.assertIn('старый путь',msg)
            self.assertIn('нет прав',msg)

    def test_missing_task(self):
        with patch.object(startup,'autostart_enabled',return_value=False),patch.object(startup,'set_autostart') as setter:
            self.assertEqual(startup.reconcile_autostart(),(False,''))
            setter.assert_not_called()
