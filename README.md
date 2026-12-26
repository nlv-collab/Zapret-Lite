# Zapret Lite

Лёгкий менеджер обхода DPI для Windows на базе **zapret 2.0.0 / winws2**.
Один `.exe`, без установки и без официального Zapret Manager.

**Актуальная версия: 1.3.0** · [Скачать](https://github.com/nlv-collab/Zapret-Lite/releases/latest)

## Возможности

- **Запуск / остановка** обхода одной кнопкой.
- **Переключатель Discord**:
  - **выключен** (по умолчанию) — Discord не обрабатывается zapret и не конфликтует с GearUP Booster: убраны профили Discord Voice/Media, порты и домены Discord;
  - **включён** — Discord обрабатывается zapret (GearUP для Discord не нужен).
- **YouTube, Instagram, Twitch и Deadlock Better Builds** работают всегда, без отдельных переключателей. Проверка стратегии включает сайт YouTube, превью, видеосервер `googlevideo` (`redirector.googlevideo.com/generate_204`) и сайт Better Builds (`builds.braydendwyer.com`).
- **Deadlock / Better Builds**: домены `builds.braydendwyer.com`, `relay.blackmore.academy`, `relay-data.blackmore.academy`, `builds.blackmore.academy` всегда обрабатываются zapret (без этого большой `app.js` зависал на ~24 КБ). Рабочие стратегии для них — `FAKE TLS AUTO ALT` и `ALT5`; `ALT11` и `ALT4` не проходят рукопожатие с сайтом. Автоподбор начинает с `FAKE TLS AUTO ALT`.
- **Диагностика** — одна кнопка «Диагностика»: проверяет базовый интернет, YouTube (сайт, превью, видеосервер), Deadlock Better Builds (страница и полный скрипт билдов), а при включённом Discord — ещё Discord API и Gateway. Показывает по пунктам, что работает и что нет.
- **Контроль падения winws2** — если обход неожиданно завершился, окно показывает «Обход остановился» и кнопку «Перезапустить». Без постоянного watchdog-опроса сайтов в фоне.
- **Boost — обрабатывать zapret** — список рядом с исключениями: адрес или домен, который должен идти через zapret. Домены Deadlock уже включены. Если домен добавить в Исключения, он убирается из Boost (и наоборот). Изменения применяются сразу.
- **Таблица стратегий** (24 встроенные):
  - статус проверки: ✓ работает / ✗ не работает / — не проверялась;
  - время последней проверки;
  - кнопки «Проверить выбранную», «Проверить все» (~1,5 мин), «Подобрать и запустить» (однократный автоподбор первой рабочей стратегии).
- **Папка стратегий zapret**:
  - автопоиск при запуске и по кнопке «Найти» (Downloads, рабочий стол, документы, диски, папки рядом с программой);
  - ручной выбор папки кнопкой «Выбрать папку…» — подходит папка `zapret-discord-youtube-…` с `bin\winws2.exe` и/или папка с файлами `general*.bat`;
  - кнопка «Встроенные» возвращает 24 встроенные стратегии;
  - если внешние стратегии были вручную очищены от Discord-профилей, при включённом Discord недостающие профили Voice/Media берутся из встроенных шаблонов.
- **Исключения** — адреса и домены, которые zapret не должен обрабатывать. Принимаются ссылки и домены, например `https://example.com/` или `example.com`. По умолчанию список пуст; домены Deadlock / Better Builds не исключайте — им нужна обработка zapret.
- **Boost** — адреса и домены, которые zapret должен обрабатывать. Принимаются ссылки и домены. Домены Deadlock / Better Builds входят в активный список всегда, даже если список Boost пуст.
- **Один экземпляр** программы и проверка запущенного официального Zapret Manager (предложит его закрыть).

## Чего здесь нет

В отличие от официального Zapret Manager, здесь нет постоянного watchdog-опроса, фоновых рейтингов и автоперебора, Telegram/MTProto, RuTracker, Minecraft, редактора глобальных списков, автообновления, автозапуска, трея и игровых фильтров портов. Только запуск/остановка, Discord, стратегии, папка стратегий, исключения, Boost, диагностика по кнопке и контроль падения winws2 (по процессу, без опроса сайтов).

## Запуск

1. Скачайте `Zapret-Lite-1.3.0.zip` из раздела **Releases** и распакуйте (или возьмите один `Zapret Lite.exe`).
2. Запустите `Zapret Lite.exe`. Windows запросит права администратора — они нужны для `winws2` и драйвера WinDivert.
3. При первом запуске на новом ПК встроенный zapret распакуется в `C:\ProgramData\ZapretLite\zapret` (путь без кириллицы).
4. Если запущен официальный Zapret Manager, программа предложит его закрыть — два менеджера одновременно работать не должны.

> При первом запуске Windows SmartScreen может показать предупреждение, так как `.exe` не подписан. Нажмите «Подробнее» → «Выполнить в любом случае».

## Как это устроено

- Оригинальные `.bat` и списки в папке zapret не изменяются. Программа сама собирает аргументы `winws2` из шаблонов стратегий и генерирует рабочие списки в `%LOCALAPPDATA%\ZapretLite\runtime\`.
- Используются только доменные профили: `Domain Quic`, `Domain TLS`, `Youtube` и Discord-профили при включённом Discord. Профиль `GooglevideoWS` (wssize) отключён: на ряде сетей он ломал загрузку видео YouTube; `googlevideo.com` обрабатывается профилями `Youtube` и `Domain TLS`. Профили по IP-адресам (`IP Quic`, `IP TLS`) и GameFilter отключены. Домены Deadlock / Better Builds всегда входят в активный общий список и обрабатываются профилем `Domain TLS`.
- При выключенном Discord из активного списка доменов убираются все Discord-домены, а порты Discord не попадают в захват `winws2`.
- Домены из списка Boost добавляются в активный общий список и обрабатываются профилем `Domain TLS`; при добавлении/удалении во время работы обход перезапускается с новыми списками.
- Падение `winws2` определяется по состоянию процесса, без сетевых проверок; автоматического перезапуска нет — только кнопка «Перезапустить».
- При смене папки стратегий сохранённые статусы проверки сбрасываются, чтобы не показывать устаревшие результаты.
- Настройки и статусы: `%LOCALAPPDATA%\ZapretLite\config.json`
- Логи: `%LOCALAPPDATA%\ZapretLite\logs\`

## Ограничение исключений

Домены в исключениях гарантированно не обрабатываются zapret, если трафик идёт напрямую (например, через GearUP). При включённом Discord не добавляйте `discord.com` в исключения — иначе он перестанет работать через zapret.

## Сборка из исходников

Нужны Python 3.12 и PyInstaller:

```powershell
pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin `
  --name "Zapret Lite" --icon "source\app.ico" `
  --add-data "source\templates;templates" `
  --add-data "source\zapret_base;zapret_base" `
  --add-data "source\app.ico;." `
  "source\zapret_lite.py"
```

Самопроверка без запуска GUI и winws2:

```powershell
python source\zapret_lite.py --selftest
# или у собранного exe:
"Zapret Lite.exe" --selftest
# результат: %LOCALAPPDATA%\ZapretLite\selftest.txt
```

Структура репозитория:

- `source/zapret_lite.py` — исходный код (Python 3.12 + tkinter);
- `source/templates/` — 24 шаблона стратегий `general*.bat`;
- `source/zapret_base/` — встроенное ядро zapret (`bin`, `lua`, `lists`, `utils`);
- `source/app.ico` — иконка.

## Благодарности

- [bol-van/zapret](https://github.com/bol-van/zapret) — `winws2` и WinDivert-компоненты;
- [Flowseal/zapret-discord-youtube](https://github.com/Flowseal/zapret-discord-youtube) — набор стратегий `zapret-discord-youtube 2.0.0`.

`zapret_base` содержит компоненты сторонних проектов, распространяемые на условиях их собственных лицензий.
