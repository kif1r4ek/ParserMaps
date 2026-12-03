# Технический справочник ParserMaps

Состояние кода проверено 3 декабря 2026 года. [Журнал изменений](RECENT_CHANGES.md) описывает, как выглядят функции для пользователя. [Архитектура](ARCHITECTURE.md) хранит требования, принятые решения и планы развития.

## Входные точки и поток данных

| Участок | Где смотреть и что искать |
| --- | --- |
| GUI | [`__main__.py`](../src/parser_maps/__main__.py) передаёт управление в [`app/main.py`](../src/parser_maps/app/main.py). Там настраиваются пути браузера, логирование, `QApplication`, иконка и главное окно. Точка входа сборки — [`packaging/run_app.py`](../packaging/run_app.py). |
| Навигация и сигналы | [`ui/main_window.py`](../src/parser_maps/ui/main_window.py) связывает «Парсинг», «Результаты», «Гибрид», «Историю» и «Настройки». `MainWindow` держит состояние кнопок задачи и пачками обновляет таблицу по таймеру 400 мс. |
| Параметры запуска | [`ui/screens/parsing.py`](../src/parser_maps/ui/screens/parsing.py) собирает `JobSpec`, включая режим, запрос, политику обогащения, лимит и географию. Число окон передаётся отдельно. [`core/job.py`](../src/parser_maps/core/job.py) преобразует контекст в `Place` источника. |
| Движок | [`core/job_service.py`](../src/parser_maps/core/job_service.py) запускает цикл `asyncio` в `QThread`. GUI получает `Progress`, `OrgFound` и `HybridReady` по Qt-сигналам. Движок создаёт один [`BrowserPool`](../src/parser_maps/browser/pool.py) на запуск. Один источник выполняется через [`Orchestrator`](../src/parser_maps/core/orchestrator.py), два — через [`HybridCoordinator`](../src/parser_maps/core/hybrid_coordinator.py). |
| Поставщики данных | [`sources/base.py`](../src/parser_maps/sources/base.py) определяет контракт `MapSource`. [`sources/factory.py`](../src/parser_maps/sources/factory.py) создаёт реализации 2ГИС и Яндекса. Разбор их форматов находится в `parse.py` каждого источника. Планирование запросов и страницы в `source.py` используют пул и [`core/ratelimit.py`](../src/parser_maps/core/ratelimit.py). Состояние лимитера хранит [`core/ratestore.py`](../src/parser_maps/core/ratestore.py). |
| Типы данных | [`core/models.py`](../src/parser_maps/core/models.py) содержит `Organization`, `Contact`, `Place`, `Mode` и `EnrichPolicy`. Передача данных от движка в UI описана в [`core/events.py`](../src/parser_maps/core/events.py). |
| CLI | [`cli.py`](../src/parser_maps/cli.py) поддерживает `geo` и `run` по населённому пункту для `2gis` или `yandex`. Текущие сценарии «Вся страна» и истории Гибрида доступны через GUI. |

В штатном потоке сначала приходят найденные организации, затем их обогащённые версии. `OrganizationsModel` обновляет карточку по `(source, source_id)`. Политика `none` использует данные списка, `filtered` и `all` задают режимы обогащения. Если меняется обработка «Пауза» и «Стоп», проверяйте оба экрана с кнопками и состояние `JobService` до запуска браузера, в ходе поиска и при завершении потока.

## Справочник ниш и география

| Данные | Формат и использование |
| --- | --- |
| [`data/niches.json`](../data/niches.json) | Объект с ключами `2gis` и `yandex`. У узла обязательное `name` и необязательный массив `children`. [`NichePicker`](../src/parser_maps/ui/niche_picker.py) лениво создаёт `QStandardItemModel` для вкладки и фильтрует дерево через `QSortFilterProxyModel`. Наружу передаётся текст выбранной конечной рубрики через `queryPicked`. |
| `data/geo.sqlite` | Справочник GeoNames из [`tools/build_geo.py`](../tools/build_geo.py), дополняемый границами городов и районов через [`tools/build_osm_areas.py`](../tools/build_osm_areas.py). Артефакт сборки создаётся локально или в CI. Репозиторий географии читает справочник, данные сборов записываются в другую БД. |
| [`data/country_areas.json`](../data/country_areas.json) | Геометрии `RU`, `BY`, `KZ` из Natural Earth 1:50m. [`geo/country.py`](../src/parser_maps/geo/country.py) читает их как Shapely и кеширует экземпляры `Area`. [`geo/area.py`](../src/parser_maps/geo/area.py) хранит общую работу с геометрией. |
| [`data/twogis_projects.json`](../data/twogis_projects.json) | Массивы адресов территорий 2ГИС по стране для общенационального обхода. [`sources/twogis/locality.py`](../src/parser_maps/sources/twogis/locality.py) читает их через `country_project_aliases`. |

### Как устроена быстрая выдача городов

[`GeoPicker`](../src/parser_maps/ui/geo_picker.py) снимает параметры в GUI-потоке и запускает один фоновый запрос. Каждое изменение увеличивает `_search_version`. `_show_results` применяет результат только для текущей версии. Если версия успела измениться, запускается поиск с последними параметрами. Виджеты и элементы списка обновляются в GUI-потоке. Для ошибок SQL показана отдельная строка. Запись выбора передаётся через `placeSelected`.

В [`geo/db.py`](../src/parser_maps/geo/db.py) общий `search_key` применяет Unicode NFKC, `casefold()` и замену `ё` на `е`. `build_search_index` заполняет таблицу `locality_search` ключами местного и ASCII-названия. Составной первичный ключ `(name_key, locality_id)` хранит обе формы в порядке поиска по префиксу. [`GeoRepository.search_localities`](../src/parser_maps/geo/repository.py) запрашивает префикс через `LIKE` с экранированием `%`, `_` и обратной косой черты. После точных совпадений выдача упорядочивается по населению, имени и ID. Если таблица индекса отсутствует, эти же правила реализованы через зарегистрированную SQLite-функцию `geo_search_key` для исходных полей. Поэтому обновление приложения совместимо со старым справочником.

### Как передаётся территория

Для населённого пункта `JobSpec` получает координаты, население, код страны и `city_path`. При выбранных районах в `area_wkb` идёт объединение их геометрий, `area_key` хранит отсортированные числовые ID через запятую, `area_label` служит подписью в истории. При выборе всех районов используется городской контекст. Если нет геометрии, источники пользуются доступным контекстом населённого пункта.

Для всей страны `GeoPicker` отдаёт `CountryHit`. `ParsingScreen` записывает `whole_country=True`, `country_code` и синтетический `city_path` вида `country:BY`. Свойство `JobSpec.place` переносит эти поля в `Place`. Ключ отделяет снимок страны от городских и районных запусков.

[`TwoGisSource._search_country`](../src/parser_maps/sources/twogis/source.py) перебирает адреса, вызывает обычный поиск для каждого и ведёт единый `seen`. Сравнение координат с `country_area` выполняется для карточек, у которых есть обе координаты. Лимит применён после проверки страны и дедупликации. Ошибки Playwright на отдельном адресе протоколируются. Если ни один проход не завершился успешно, источник выдаёт ошибку.

[`YandexSource.search`](../src/parser_maps/sources/yandex/source.py) строит стартовые квадраты `cover_country` с `COUNTRY_SEED_Z = 9` из [`tiling.py`](../src/parser_maps/sources/yandex/tiling.py). Большой диапазон долготы делится на участки с отдельными границами. Рабочие просматривают первую страницу `state-view` и последующие страницы выдачи. Квадраты с плотной выдачей разбиваются на дочерние в пределах `MAX_Z`. Для поиска по стране нужны обе координаты в пределах полигона. Общий `seen` защищает от дублей. Полнота зависит от выдачи самого источника.

## Интерфейс, контакты и экспорт

- [`ui/theme.py`](../src/parser_maps/ui/theme.py) формирует QSS для светлой и тёмной тем, включая рамки, фокус, пункты списков, скроллбары и цвета SVG-стрелок. Смотрите [`ui/widgets.py`](../src/parser_maps/ui/widgets.py) для `ThemedComboBox`, `StepSpinBox` и `JobButton`. `StepSpinBox.stepBy` снимает выделение текста после шага.
- [`ui/motion.py`](../src/parser_maps/ui/motion.py) анимирует прозрачность подложки через `QPropertyAnimation`. Для стрелок область наведения берётся из `QStyle.subControlRect`. Подложка прозрачна для событий мыши. Так подсвечивается конкретная стрелка, а клики продолжают попадать в исходный виджет. [`ui/job_controls.py`](../src/parser_maps/ui/job_controls.py) связывает кнопки управления задачей и статус на экранах.
- [`ui/organization_card.py`](../src/parser_maps/ui/organization_card.py) рисует общую карточку в `QTextBrowser`. `_site_label` и `_social_label` сокращают видимый текст. `_web_url` нормализует адрес для перехода и допускает только валидный HTTP(S) с хостом. `_social_url` поддерживает переход WhatsApp и сохраняет параметры при преобразовании `whatsapp://send`. Действия маршрутизируются через `QDesktopServices.openUrl`. Для копирования используется отдельная локальная схема `parsermaps-copy`, которую обработчик направляет в `QApplication.clipboard()`.
- Ресурс [`copy.png`](../src/parser_maps/ui/assets/copy.png) окрашивается при подготовке изображения. `set_organization` регистрирует его в `QTextDocument` после очистки содержимого. Свежая регистрация важна при смене строки. Оригинальные данные экранируются перед вставкой в HTML. Клик по значку мышью снимает фокус с панели после обработки контакта.
- [`ui/screens/results.py`](../src/parser_maps/ui/screens/results.py) даёт доступ к обычной таблице, фильтрам и карточке. Столбцы выгрузки описаны в [`export/columns.py`](../src/parser_maps/export/columns.py), обычная выгрузка в [`export/exporter.py`](../src/parser_maps/export/exporter.py), выгрузка сопоставлений в [`export/hybrid_export.py`](../src/parser_maps/export/hybrid_export.py). Текущий экспорт обычных результатов использует отфильтрованный набор. Текстовые сокращения контактов и отметки лидов принадлежат интерфейсу.

## Локальная база и отметки лидов

[`storage/db.py`](../src/parser_maps/storage/db.py) открывает SQLite с WAL, внешними ключами и `synchronous=NORMAL`. `Database.session()` фиксирует транзакцию после успешного выхода и откатывает её при исключении. Текущая инициализация вызывает `Base.metadata.create_all()` для недостающих таблиц и `_apply_light_migrations` для добавления колонок. Правило проекта для дальнейших миграций зафиксировано в [CLAUDE.md](../CLAUDE.md#правила-кода). Alembic указан в зависимостях, текущий запуск приложения использует описанную инициализацию.

[`ProcessedLead`](../src/parser_maps/storage/schema.py) содержит составной первичный ключ `(source, source_id)`. `org_source` хранит снимки карточек с ключом `(source, source_id, job_id)`. Отметка отделена от снимков, поэтому обновление карточки, новое задание и удаление старых результатов по сроку хранения не сбрасывают её. Для старого файла базы таблица создаётся при открытии. Карточка без записи считается необработанной.

[`OrganizationsModel`](../src/parser_maps/ui/table_model.py) читает ключи в `set` и выставляет `Qt.CheckStateRole` в первой колонке. [`LeadRepository`](../src/parser_maps/storage/repository.py) добавляет ключи идемпотентной вставкой, снимает отметки пакетным удалением по 400 ключей в рамках одной транзакции. При массовом сбросе модель пересекает отмеченные ключи со всеми организациями открытого набора, включая скрытые фильтром. Видимое состояние меняется после успешной записи. При исключении `processedSaveFailed` передаётся на экран результатов.

## Сопоставление и история Гибрида

### Получение данных и построение строк

1. `JobService` запускает `HybridCoordinator`, тот создаёт верхнеуровневый `job` с `mode='hybrid'` и статусом `running`. Число работников каждого источника задаётся `max(1, pool.size // 2)`.
2. Оба источника запрашиваются через `asyncio.gather`. `JobRepository.recent_job_orgs` ищет недавно завершённый снимок по режиму источника, запросу, `city_path`, `area_key` и достаточному покрытию `max_items`. Срок свежести по умолчанию 30 дней. Снимок с большим охватом возвращается целиком. Политика обогащения сохранена у задания, в условиях выбора снимка её сейчас нет. Если подходящей записи нет, создаётся обычный запуск источника со своим заданием.
3. [`hybrid/matcher.py`](../src/parser_maps/hybrid/matcher.py) сравнивает название, телефоны, домены, адрес и координаты. Базовые веса `0.35`, `0.25`, `0.15`, `0.15`, `0.10` нормируются по доступным данным. Если у обеих карточек есть координаты и расстояние больше порога, пара отбрасывается. Порог сходства `0.80`, расстояние `100 м` по умолчанию, оба настраиваются в `Settings`. Выбор пар жадный, один-к-одному по убыванию оценки. Перебор использует вложенные циклы по двум наборам, поэтому большой общенациональный Гибрид может упираться в стоимость сопоставления.
4. [`hybrid/runner.py`](../src/parser_maps/hybrid/runner.py) превращает пары и одиночки в `HybridRow`. Пары идут первыми, затем сортировка по названию. Признаки различий включают `phone`, `site` и `site_presence`. `HybridReady` содержит строки и счётчики. [`ui/hybrid_model.py`](../src/parser_maps/ui/hybrid_model.py) предоставляет значения и оформление таблице, [`ui/screens/hybrid.py`](../src/parser_maps/ui/screens/hybrid.py) открывает две панели через общий `OrganizationCard`.

### Запись и восстановление

В `JobRepository.save_hybrid_result` каждая уникальная нормализованная карточка сохраняется в `org_source` с ID верхнеуровневого задания Гибрида. `job.stats_json` хранит `row_count` и упорядоченный массив `pairs`. Каждая строка имеет `name`, `gis`, `yandex`, `score` и `diffs`. `gis` и `yandex` — ID карточек соответствующего источника или `null`. Таким образом, история содержит самостоятельный снимок с теми же парами и различиями, которые видел пользователь. Поля `status` и `finished_at` записываются в той же транзакции, что готовый результат.

[`HistoryScreen.reload`](../src/parser_maps/ui/screens/history.py) выводит до 200 последних заданий. Для обычных режимов используется число связанных карточек, для Гибрида — `json_extract(stats_json, '$.row_count')`, без загрузки массива пар для всех строк истории. `MainWindow._open_job` определяет режим сохранённого задания. Для Гибрида `load_hybrid_result` собирает `HybridRow` по сохранённым ID и открывает вкладку Гибрида. Для одиночного источника `row_to_org` загружает карточки и открывает «Результаты». При отсутствии снимка у незавершённого или ошибочного Гибрида возвращается пустой `HybridReady`.

### Сроки хранения

[`app/config.py`](../src/parser_maps/app/config.py) задаёт `snapshot_fresh_days=30` и `retention_days=90`. При запуске `MainWindow` выполняет `purge_expired`. Для карточек порог применяется к `fetched_at`, для заданий — к `created_at`. Записи `job` со статусом `running` исключены при удалении заданий. Отдельная таблица отметок лидов живёт независимо от срока хранения истории.

## Как проверять изменения

Целевая среда — Windows и Python 3.12. Из WSL можно запускать Windows-программы `uv.exe` и `cmd.exe`. Примеры ниже выполняются из корня проекта в Bash. Если `uv.exe` отсутствует в `PATH`, подставьте полный путь к Windows-версии uv. Для интерактивного запуска используйте отдельную папку пользовательских данных, чтобы проверка не смешивалась с рабочей историей.

```bash
uv.exe sync
uv.exe run python -m playwright install chromium
uv.exe run python tools/build_geo.py
uv.exe run python -m parser_maps
```

```bash
uv.exe run ruff check .
uv.exe run mypy src
uv.exe run pytest -q --basetemp build/pytest-check
```

`pyproject.toml` исключает `live` из обычного прогона. Для точечной проверки под Windows с настоящей темой Qt можно передать `QT_QPA_PLATFORM=windows` через `WSLENV`. Без переопределения UI-тесты задают `offscreen`. Если общий запуск в Windows завершается нестабильно на остановке Qt, полезно запустить тесты в отдельных процессах с разными каталогами `--basetemp`.

```bash
uv.exe run pytest -q tests/unit/test_ui_smoke.py --basetemp build/pytest-check-ui
uv.exe run pytest -q tests/unit --ignore=tests/unit/test_ui_smoke.py --basetemp build/pytest-check-core
QT_QPA_PLATFORM=windows WSLENV="${WSLENV:+$WSLENV:}QT_QPA_PLATFORM/u" \
  uv.exe run pytest -q tests/unit/test_ui_smoke.py --basetemp build/pytest-check-native-ui
```

| Участок | Целевые проверки |
| --- | --- |
| Ниши и страна | [`test_ui_smoke.py`](../tests/unit/test_ui_smoke.py) — `test_niche_picker_and_whole_country_job`. [`test_country_search.py`](../tests/unit/test_country_search.py) — лимит после дедупликации, фильтрация координат и покрытие по обе стороны 180-го меридиана. |
| Город и районы | [`test_geo.py`](../tests/unit/test_geo.py) и [`test_geo_areas.py`](../tests/unit/test_geo_areas.py) — точное имя, регистр, `ё`, буквальные символы, границы и старый справочник. `test_city_input_discards_superseded_search` проверяет, что старый ответ не заменит новый. |
| Оформление и контакты | `test_hover_animation_preserves_clicks`, `test_spinbox_arrow_leaves_value_unselected` и `test_result_contacts_open_and_copy`. Визуально на Windows проверяются обе темы, зоны стрелок, открытый список, скроллбар и отсутствие рамки после копирования. |
| Лиды | `test_processed_lead_checkbox_and_bulk_reset_persist` — открытие той же базы, независимость карточек по источнику и массовый сброс с активным фильтром. |
| Гибрид | `test_hybrid_row_opens_both_source_cards` и `test_hybrid_history_reopens_saved_pairs`. [`test_hybrid.py`](../tests/unit/test_hybrid.py) проверяет алгоритм сопоставления, [`test_storage.py`](../tests/unit/test_storage.py) — круговое преобразование данных, срок хранения и повторное использование снимков. |
| Движок и остановка | [`test_job_service.py`](../tests/unit/test_job_service.py) и [`test_orchestrator.py`](../tests/unit/test_orchestrator.py). |

Для быстрой живой проверки можно ограничить запуск тремя карточками. Сетевой сценарий использует реальные карты и зависит от их доступности. Для сценария Гибрида запускайте GUI и откройте результат из истории после перезапуска приложения.

```bash
uv.exe run python -m parser_maps.cli geo "Минск"
uv.exe run python -m parser_maps.cli run 2gis "Москва" "кафе" --limit 3 --policy none
uv.exe run pytest -q -m live --basetemp build/pytest-check-live
```

### Что известно о предыдущей проверке

При пересборке 3 декабря на Windows прошли 108 тестов движка и 14 тестов интерфейса в отдельных прогонах. Нативный прогон Qt вывел результат `14 passed`, после чего вышел с кодом `9`. Повтор в режиме `offscreen` завершился с кодом `0`. Ruff и mypy прошли. Проверены запуск основного `.exe`, восстановление пары Гибрида с кодом из упакованного архива и целостность встроенного `geo.sqlite`. Установщик установил ту же сборку в тестовую папку. После запуска и удаления программы тестовая SQLite осталась на месте. Логи сборки и проверок лежат в `build/windows-rebuild-20261203-RdK3ic/`.

В локальном живом прогоне 29 ноября сценарий «Москва, кафе», до трёх результатов на источник, вернул шесть одиночных строк. Успешное сохранение и восстановление настоящей пары покрыто синтетическим UI-тестом. Отдельная живая попытка по Беларуси на ту же дату столкнулась с тайм-аутом 2ГИС. Локальные журналы находятся в `build/hybrid-history/`. Прогон всей страны без лимита не зафиксирован.

## Сборка для Windows и диагностика

Из Windows `cmd` запускайте основной скрипт из корня проекта. Сборка создаёт папку приложения. Если `iscc` доступен в `PATH`, скрипт также собирает установщик.

```bat
packaging\build.bat
```

1. [`packaging/build.bat`](../packaging/build.bat) устанавливает группу зависимостей `build`, готовит географию при отсутствии `data/geo.sqlite`, устанавливает Chromium в `build/ms-playwright` и запускает PyInstaller. Для обычной пересборки используется существующий справочник. `PARSER_MAPS_BUILD_OSM=1` включает отдельный шаг загрузки районов.
2. [`packaging/parser_maps.spec`](../packaging/parser_maps.spec) делает согласованную копию GeoNames/OSM с помощью SQLite backup API, обновляет поисковый индекс и проверяет `PRAGMA quick_check`. В бандл идут данные географии, три JSON-справочника, UI-ресурсы, `app.ico` и Chromium. Файлы `chromium_headless_shell` и `ffmpeg` исключены. Исполняемый файл берёт иконку из `packaging/app.ico`, Qt-окно получает её через `QApplication`.
3. Результат PyInstaller — папка `dist/ParserMaps` с `ParserMaps.exe` и `_internal`. При обновлении основной сборки Windows может удерживать файлы открытого приложения. Проверяемый вариант можно собрать в отдельную папку с `--distpath` и `--workpath`, запустить его на отдельном профиле и заменить основную папку после закрытия приложения.
4. [`packaging/installer.iss`](../packaging/installer.iss) берёт всю `dist/ParserMaps`. Для обновления только установщика после упаковки приложения выполните `iscc packaging\installer.iss`. В CI на теге сборка создаёт артефакт `ParserMaps-Setup.exe`. Публикация в GitHub Releases — отдельный шаг. [Конфигурация CI](../.github/workflows/ci.yml)

Пути пользовательских данных задаёт `Settings`. По умолчанию в Windows это `%LOCALAPPDATA%\ParserMaps`. `PARSER_MAPS_HOME` задаёт отдельный корень. Для передачи значения из WSL используйте Windows-путь и добавьте `PARSER_MAPS_HOME/u` в `WSLENV`. В каталоге находятся `parser_maps.db`, `ui_state.json`, `rate_state.json`, кэш разрешённых проектов `twogis_projects.json`, `browser_profile/` и `logs/`. Географический справочник в исходниках берётся из `data/geo.sqlite`, в сборке — из `_internal/data/geo.sqlite`. При отсутствии поставляемого справочника используется путь из настроек. Правила разрешения ресурсов находятся в [`app/resources.py`](../src/parser_maps/app/resources.py).

Для диагностики сначала определите, что запущено — исходники, основная локальная папка или приложение из установщика. Сверьте дату файлов и лог сборки. Если нет городов, проверьте наличие `geo.sqlite` в соответствующем месте. Если карт не видно после старта задачи, проверьте `logs/`, путь Chromium и состояние подключения. При проверке истории откройте правильный `parser_maps.db` с выбранным профилем. Сборки, кеши, журналы и рабочие профили игнорируются Git.

## Где заканчивается текущая реализация

- История восстанавливает сохранённые результаты. Продолжение незавершённой задачи после перезапуска, постоянная очередь задач и SQL-фильтрация результатов пока описаны как планы.
- Рубрики поставляются в JSON. Автоматическое обновление, общая таксономия двух карт, избранные и недавние населённые пункты остаются в требованиях.
- Сопоставление Гибрида использует правила и пороги из `hybrid/`. Интеграции ML и загрузчик плагинов в текущем рабочем сценарии отсутствуют. Исходные требования к развитию перечислены в [архитектуре](ARCHITECTURE.md#17-этапы).
