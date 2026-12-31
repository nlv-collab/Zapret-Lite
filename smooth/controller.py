import time
import queue
import threading
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from source import zapret_lite as core
from . import monitor as mon, storage, startup, updates

APP_VERSION='1.7.16'
HISTORY_SAVE_INTERVAL=30.0
DEFAULTS=dict(mode='stable', theme='light', motion=True, updates=False, discord=False,
              instagram=False, boost=[], last='', choice='', custom='')

class Controller:
    """One writer for process lifecycle, configuration and observations."""
    def __init__(self, base, engine=None):
        self.base=base
        self.engine=engine or core.WinwsEngine(base/'zapret_base')
        values=storage.read(core.CONFIG_PATH,{})
        if not isinstance(values,dict): values={}
        migrated=(values.get('mode')=='game' or 'game' in values)
        self.cfg={k:values.get(k,v) if type(values.get(k)) is type(v) else v for k,v in DEFAULTS.items()}
        if values.get('mode')=='game': self.cfg['mode']='manual'
        if self.cfg['mode'] not in mon.MODES: self.cfg['mode']='stable'
        self.cfg['boost']=list(dict.fromkeys(x for x in self.cfg['boost'] if isinstance(x,str) and core.normalize_domain(x)==x))
        self.files()
        self.histpath=core.APP_DATA/'samples.json'
        self.history=[r for r in storage.read(self.histpath,[]) if isinstance(r,list) and len(r)==4 and isinstance(r[0],(int,float)) and r[0]>time.time()-604800]
        self.history_dirty=False
        self.history_due=0.0
        self.logs=[]
        self.logger=logging.getLogger('smooth.'+str(id(self)))
        self.logger.setLevel(logging.INFO)
        self.logger.addHandler(RotatingFileHandler(core.LOG_DIR/'smooth.log',maxBytes=512000,backupCount=3,encoding='utf8'))
        self.q=queue.Queue()
        self.abort=threading.Event()
        self.closed=threading.Event()
        self.done=threading.Event()
        self.policy=mon.Policy()
        self.running=''
        self.results={}
        self.unverified=''
        self.due=0
        self.busy=''
        self.crashes=[]
        self.changes=[]
        self.autostart=False
        self.release=''
        self.snapshot={}
        self._loop_started=False
        self._finished=threading.Event()
        self._release_busy=threading.Event()
        self.log('Zapret Lite · Smooth '+APP_VERSION)
        try:
            self.autostart,msg=startup.reconcile_autostart()
            if msg: self.log(msg)
        except Exception as exc:
            self.log_exception('Автозапуск',exc)
        if migrated:
            self.log('Настройки обновлены: игровой режим удалён')
            self.persist()
        self.publish()

    def files(self):
        folder=Path(self.cfg['custom']) if self.cfg['custom'] else None
        if not folder or not core.is_strategies_dir(folder):
            self.cfg['custom']=''
            folder=None
        self.engine.templates_dir=folder
        self.names=core.template_filenames(folder)
        if not self.names: raise ValueError('Нет стратегий')
        if self.cfg['choice'] not in self.names:
            self.cfg['choice']=core.candidate_order({},self.names)[0]
        if self.cfg['last'] not in self.names: self.cfg['last']=''

    def log(self,msg):
        message=str(msg).replace('\n',' ')[:280]
        self.logs=([time.strftime('%H:%M:%S')+'   '+message]+self.logs)[:120]
        self.logger.info(self.logs[0])

    def log_exception(self,context,exc):
        self.log(f'Ошибка · {context}: {type(exc).__name__}: {exc}')
        try:
            self.logger.error('%s: %s', context, exc, exc_info=(type(exc),exc,exc.__traceback__))
        except Exception:
            pass

    def probe_error(self,name,exc):
        self.log(f'Ошибка · проверка {name}: {type(exc).__name__}: {exc}')
        try:
            self.logger.error('Проверка %s: %s', name, exc, exc_info=(type(exc),exc,exc.__traceback__))
        except Exception:
            pass

    def persist(self):
        try: storage.save(core.CONFIG_PATH,self.cfg)
        except OSError: self.log('Настройки не сохранены. Проверьте права на папку.')

    def order(self):
        initial=core.candidate_order({'strategy':self.cfg['choice'],'last_good':self.cfg['last']},self.names)
        now=time.time()
        scores={n:mon.rank(self.history,n,now) for n in self.names}
        return sorted(initial,key=lambda n:-scores[n])

    def publish(self):
        now=time.time()
        profiles=[dict(id=n,name=core.short_display_name(n),day=mon.stats(self.history,n,now,1),
                       week=mon.stats(self.history,n,now)) for n in self.order()]
        self.snapshot=dict(release=self.release,cfg=self.cfg.copy(), profiles=profiles, logs=self.logs, results=self.results,
                           busy=self.busy, running=self.running, unverified=self.unverified, autostart=self.autostart)

    def flush_history(self,force=False,now=None):
        if not self.history_dirty: return
        now=time.monotonic() if now is None else now
        if not force and now<self.history_due: return
        try: storage.save(self.histpath,self.history)
        except OSError:
            self.log('Не удалось записать статистику')
            return
        self.history_dirty=False
        self.history_due=now+HISTORY_SAVE_INTERVAL

    def start(self,name):
        if self.closed.is_set(): return
        if name not in self.names: raise ValueError('Неизвестный профиль')
        self.stop()
        self.engine.start(name,self.cfg['discord'],self.cfg['boost'])
        self.running=name
        self.unverified=''
        self.due=time.monotonic()+30
        self.policy=mon.Policy()
        self.log('Запуск · '+core.short_display_name(name)+' · PID '+str(self.engine.proc.pid))
        self.publish()

    def stop(self):
        self.engine.stop()
        if self.running: self.log('Остановлен собственный процесс')
        self.running=''
        self.results={}
        self.unverified=''
        self.flush_history(force=True)

    def probe(self, record=True):
        name=self.running
        res=mon.check(self.cfg['discord'],self.cfg['instagram'],cancel=self.abort,on_error=self.probe_error)
        if self.closed.is_set() or self.abort.is_set() or not res or not self.engine.is_running(): return {}
        self.results=res
        for service,r in res.items():
            self.log(service+' · '+r['status']+' · '+r['detail'])
        if record:
            t=time.time()
            row=[t,name]+[res[k]['status'] for k in mon.SERVICES]
            self.history=[x for x in self.history if t-x[0]<604800][-9999:]+[row]
            self.history_dirty=True
            self.flush_history()
            if mon.success(res):
                if self.unverified:
                    self.log('Проверка подтвердила профиль')
                    self.unverified=''
                if self.cfg['last']!=name:
                    self.cfg['last']=name
                    self.persist()
        return res

    def select(self, suspects=None):
        old=self.running
        if not mon.network():
            self.log('Контрольные сайты недоступны. Подбор отложен.')
            self.due=time.monotonic()+60
            return
        if self.abort.is_set(): return
        if old:
            res=self.probe()
            if not res: return
            if mon.success(res) or (suspects and not any(res[k]['status']=='fail' for k in suspects)):
                self.log('Оставлена текущая стратегия')
                self.policy=mon.Policy()
                self.due=time.monotonic()+60
                return
        if suspects and not mon.network(): return
        if self.abort.is_set(): return
        if suspects: self.changes.append(time.monotonic())
        order=[n for n in self.order() if n!=old][:3 if suspects else len(self.names)]
        try:
            for i,n in enumerate(order):
                if self.abort.is_set() or self.closed.is_set(): break
                self.busy=f'Подбор · {i+1} из {len(order)}'
                self.publish()
                try:
                    self.start(n)
                    if self.abort.wait(0.9): break
                    res=self.probe()
                    if not res: continue
                    if mon.success(res):
                        self.cfg['choice']=n
                        self.persist()
                        self.log('Оставлен проверенный процесс')
                        return
                    if all(res[k]['status']!='fail' for k in mon.SERVICES):
                        if not old:
                            self.unverified=n
                            self.log('Проверка неполная — профиль запущен, но не подтверждён')
                            self.publish()
                            return
                except (core.EngineError,OSError) as exc:
                    self.log(str(exc))
                    if 'другой winws' in str(exc): break
        except Exception as exc:
            self.log_exception('Подбор',exc)
            self.restore(old)
            raise
        self.restore(old)
        self.unverified=''
        self.log('Подбор отменён' if self.abort.is_set() else 'Подходящая замена не найдена')

    def restore(self,old):
        if self.closed.is_set(): return
        if old and (self.running!=old or not self.engine.is_running()):
            self.start(old)
            self.log('Возврат к предыдущему профилю')
        elif not old: self.stop()
        self.unverified=''
        self.policy.until=time.monotonic()+600
        self.due=time.monotonic()+180

    def tick(self):
        now=time.monotonic()
        if not self.running: return
        if not self.engine.is_running():
            name=self.running
            code=self.engine.exit_code()
            self.log(f'Неожиданный выход winws2 · код {code}')
            self.stop()
            self.busy='Восстановление'
            self.crashes=[x for x in self.crashes if now-x<600]
            if len(self.crashes)<3:
                self.crashes.append(now)
                self.start(name)
            else: self.log('Три перезапуска за 10 мин. Запустите вручную.')
            self.publish()
            return
        if now<self.due: return
        self.due=now+60
        self.busy='Проверка'
        self.publish()
        res=self.probe()
        if not res: return
        interval,suspects=self.policy.observe(res,self.cfg['mode'])
        self.due=time.monotonic()+interval
        self.changes=[x for x in self.changes if now-x<1800]
        if suspects and len(self.changes)<2 and not self.abort.is_set():
            self.policy.until=now+300
            self.select(suspects)
            self.policy.until=time.monotonic()+300

    def command(self,k,v):
        if k=='_release':
            self.release=v
            return
        if k=='clear_logs':
            self.logs=[]
            return
        if k=='rollback' and not self.running:
            prev=storage.read(core.CONFIG_PATH.with_suffix('.bak'),{})
            if not isinstance(prev,dict) or not prev or any(type(prev.get(key)) is not type(d) for key,d in DEFAULTS.items()):
                raise ValueError('Нет подходящей копии')
            if prev['custom']!=self.cfg['custom']:
                raise ValueError('Сначала верните прежнюю папку стратегий')
            mode='manual' if prev.get('mode')=='game' else prev.get('mode')
            if mode not in mon.MODES or any(not isinstance(x,str) or core.normalize_domain(x)!=x for x in prev['boost']):
                raise ValueError('Копия повреждена')
            self.cfg={key:(mode if key=='mode' else prev[key]) for key in DEFAULTS}
            self.files()
            self.log('Настройки восстановлены')
        elif k=='stop': self.stop()
        elif k=='check' and self.running:
            self.probe()
            self.due=time.monotonic()+60
        elif k=='auto': self.select()
        elif k=='start' and v in self.names:
            old=self.running
            try: self.start(v)
            except Exception:
                self.restore(old)
                raise
            self.cfg['choice']=v
        elif k=='startup' and isinstance(v,bool):
            ok,msg=startup.set_autostart(v)
            self.autostart=bool(startup.autostart_enabled() and startup.autostart_is_current())
            if not ok: self.log('Автозапуск · '+msg)
        elif k=='mode' and v in mon.MODES:
            self.cfg[k]=v
            self.policy=mon.Policy()
            self.due=time.monotonic()+30
        elif k=='theme' and v in ('light','dark'): self.cfg[k]=v
        elif k in ('motion','instagram','discord','updates') and isinstance(v,bool):
            if k=='discord' and self.running: raise ValueError('Сначала остановите подключение')
            self.cfg[k]=v
            if k=='instagram': self.results={a:b for a,b in self.results.items() if a!='Instagram'}
        elif k=='boost' and not self.running:
            domains=[core.normalize_domain(x) for x in str(v).split()]
            if len(domains)>150 or None in domains: raise ValueError('Проверьте список доменов')
            self.cfg[k]=list(dict.fromkeys(domains))
            self.log('Список доменов сохранён')
        elif k=='folder' and not self.running:
            if v and not core.is_strategies_dir(Path(v)): raise ValueError('В папке нет стратегий')
            self.cfg['custom']=v
            self.cfg['last']=''
            self.files()
            self.history=[]
            self.history_dirty=False
            self.history_due=0
            try: storage.save(self.histpath,[])
            except OSError: self.log('Не удалось записать статистику')
        else: raise ValueError('Сейчас действие недоступно')
        self.persist()

    def request_release_check(self):
        if self.closed.is_set() or self._release_busy.is_set(): return
        self._release_busy.set()
        def work():
            try:
                msg=updates.check(force=True)
                if not self.closed.is_set(): self.q.put(('_release',msg))
            except Exception as exc:
                self.probe_error('обновления',exc)
            finally:
                self._release_busy.clear()
        threading.Thread(target=work,daemon=True,name='ZapretLiteUpdateCheck').start()

    def submit(self,k,v=None):
        if k in ('cancel','stop'): self.abort.set()
        if k!='cancel': self.q.put((k,v))

    def _finish(self):
        if self._finished.is_set(): return
        try: self.stop()
        except Exception as exc: self.log_exception('Завершение',exc)
        finally:
            self._finished.set()
            self.done.set()

    def loop(self):
        self._loop_started=True
        try:
            while not self.closed.is_set():
                try:
                    try: cmd=self.q.get(timeout=0.65)
                    except queue.Empty: cmd=None
                    if self.closed.is_set() or cmd and cmd[0]=='_shutdown': break
                    self.abort.clear()
                    if cmd:
                        self.busy='Применение'
                        self.publish()
                        self.command(*cmd)
                    else: self.tick()
                except Exception as exc:
                    self.log_exception('Команда',exc)
                    self.due=time.monotonic()+60
                finally:
                    if self.busy and not self.closed.is_set():
                        self.busy=''
                        self.publish()
        finally:
            self._finish()

    def close(self,timeout=4.0):
        self.closed.set()
        self.abort.set()
        try: self.q.put_nowait(('_shutdown',None))
        except Exception: pass
        if self._loop_started:
            if not self.done.wait(timeout):
                self.log('Завершение затянулось — останавливаю winws2 принудительно')
                try: self.engine.stop()
                except Exception as exc: self.log_exception('Остановка',exc)
        else:
            self._finish()
