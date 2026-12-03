# Инструкции для работы с ParserMaps

ParserMaps — бесплатное десктоп-приложение для Windows x64. Оно собирает карточки организаций из 2ГИС и Яндекс Карт в Беларуси, Казахстане и России. Режим **Гибрид** сопоставляет карточки двух источников. Результаты и история сохраняются локально. Для выгрузки доступны XLSX и CSV. Стек — Python 3.12, `uv`, PySide6 Widgets и QSS, Playwright с Chromium, `asyncio`, SQLAlchemy и SQLite WAL, PyInstaller и Inno Setup.

## С чего начать

1. Выполни `git status --short --untracked-files=all` и `git log -8 --oneline --decorate`. В рабочем дереве часто есть готовые локальные доработки. Сохраняй пользовательские изменения и читай только относящийся к задаче diff.
2. Открой [последние изменения](docs/RECENT_CHANGES.md), если нужен контекст текущего поведения или состояние сборки. Там зафиксирован срез от 3 декабря 2026 года. При более свежей работе сверь сведения с исходниками и Git.
3. Найди нужную строку в карте ниже. В [техническом справочнике](docs/IMPLEMENTATION_GUIDE.md) есть схемы данных, команды и сценарии проверки. [Архитектура](docs/ARCHITECTURE.md) содержит требования и планы, реализацию сверяй с указанными файлами. [CLAUDE.md](CLAUDE.md) хранит правила репозитория.
4. Для задачи по установленной версии уточни по локальным файлам, какую версию проверяешь. Исходники, `dist/ParserMaps`, `dist/ParserMaps-Setup.exe` и GitHub Release могут относиться к разным снимкам кода.

## Карта проекта

| Задача | Открой сначала |
| --- | --- |
| Запуск, навигация, переходы и статус задачи | [`app/main.py`](src/parser_maps/app/main.py), [`ui/main_window.py`](src/parser_maps/ui/main_window.py) |
| Форма «Парсинг», окна браузера, режимы карточек | [`ui/screens/parsing.py`](src/parser_maps/ui/screens/parsing.py), [`core/job.py`](src/parser_maps/core/job.py), [`ui/job_controls.py`](src/parser_maps/ui/job_controls.py) |
| Дерево ниш | [`ui/niche_picker.py`](src/parser_maps/ui/niche_picker.py), [`data/niches.json`](data/niches.json) |
| Города, регионы и районы | [`ui/geo_picker.py`](src/parser_maps/ui/geo_picker.py), [`geo/repository.py`](src/parser_maps/geo/repository.py), [`geo/db.py`](src/parser_maps/geo/db.py) |
| Режим «Вся страна» | `CountryHit` в [`geo/repository.py`](src/parser_maps/geo/repository.py), [`geo/country.py`](src/parser_maps/geo/country.py), [`sources/twogis/source.py`](src/parser_maps/sources/twogis/source.py), [`sources/yandex/tiling.py`](src/parser_maps/sources/yandex/tiling.py) |
| Сеть, Chromium и состояние работы | [`core/job_service.py`](src/parser_maps/core/job_service.py), [`core/orchestrator.py`](src/parser_maps/core/orchestrator.py), [`browser/pool.py`](src/parser_maps/browser/pool.py), [`core/ratelimit.py`](src/parser_maps/core/ratelimit.py) |
| Поиск или новые поля отдельной карты | [`sources/twogis/`](src/parser_maps/sources/twogis/), [`sources/yandex/`](src/parser_maps/sources/yandex/), [`core/models.py`](src/parser_maps/core/models.py) |
| Обычная таблица, фильтры, отметки лидов | [`ui/screens/results.py`](src/parser_maps/ui/screens/results.py), [`ui/table_model.py`](src/parser_maps/ui/table_model.py), `LeadRepository` в [`storage/repository.py`](src/parser_maps/storage/repository.py) |
| Ссылки, видимые подписи и значок копирования | [`ui/organization_card.py`](src/parser_maps/ui/organization_card.py), [`ui/assets/`](src/parser_maps/ui/assets/) |
| Сопоставление Гибрида | [`core/hybrid_coordinator.py`](src/parser_maps/core/hybrid_coordinator.py), [`hybrid/runner.py`](src/parser_maps/hybrid/runner.py), [`hybrid/matcher.py`](src/parser_maps/hybrid/matcher.py), [`ui/screens/hybrid.py`](src/parser_maps/ui/screens/hybrid.py) |
| История и SQLite | [`ui/screens/history.py`](src/parser_maps/ui/screens/history.py), `MainWindow._open_job`, [`storage/db.py`](src/parser_maps/storage/db.py), [`storage/schema.py`](src/parser_maps/storage/schema.py), [`storage/repository.py`](src/parser_maps/storage/repository.py) |
| Экспорт | [`export/`](src/parser_maps/export/), [`ui/filters.py`](src/parser_maps/ui/filters.py) |
| Темы, стрелки, наведение и скроллбары | [`ui/theme.py`](src/parser_maps/ui/theme.py), [`ui/widgets.py`](src/parser_maps/ui/widgets.py), [`ui/motion.py`](src/parser_maps/ui/motion.py) |
| Настройки и файловые пути | [`app/config.py`](src/parser_maps/app/config.py), [`app/resources.py`](src/parser_maps/app/resources.py) |
| Локальная сборка, установщик и CI | [`packaging/build.bat`](packaging/build.bat), [`packaging/parser_maps.spec`](packaging/parser_maps.spec), [`packaging/installer.iss`](packaging/installer.iss), [`.github/workflows/ci.yml`](.github/workflows/ci.yml) |

Пути `app/`, `core/`, `ui/`, `geo/`, `storage/`, `sources/`, `hybrid/` и `export/` относятся к `src/parser_maps/`.

## Что сохранять при доработках

- Документация, обращение к пользователю, строки интерфейса и коммиты — на русском. Идентификаторы и новые имена файлов — на английском. Коммиты, отправку в GitHub и публикацию выпуска выполняй по запросу пользователя.
- Запросы к картам остаются внутри реализаций `MapSource`, через `BrowserPool` и лимитер. GUI получает события движка через Qt. Для тяжёлых операций и запросов справочника используй существующие фоновые механизмы.
- В поиске города сохраняй ранжирование точного имени перед префиксом, запасной путь для старого `geo.sqlite` и отбрасывание устаревших результатов. Новые SQLite-справочники собираются в `data/geo.sqlite`, а городские геометрии и районы зависят от покрытия OSM.
- Страна, город и набор районов влияют на ключ снимка. Для страны хранится `city_path=country:<код>`. Для набора районов сохраняется `area_key` из отсортированных ID. Проверяй оба ключа, когда меняешь выбор территории или переиспользование снимков.
- В обычной таблице отметка лидов идентифицируется `(source, source_id)`. Массовый сброс работает по текущему открытому набору целиком. Снимки карточек привязаны к конкретному заданию. Форматы таблиц и история описаны в [техническом справочнике](docs/IMPLEMENTATION_GUIDE.md#локальная-база-и-отметки-лидов).
- Для старой истории Гибрида источник истины — записанные пары в `job.stats_json` и карточки этого задания в `org_source`. Сохранение должно пережить закрытие окна, а открытие из истории должно показывать те же строки и карточки без новых запросов к картам.
- Общий `OrganizationCard` используют обычные результаты и обе панели Гибрида. Отдельно проверяй видимую подпись, адрес перехода и значение буфера обмена. При изменении QSS и стрелок проверь светлую и тёмную темы, мышь и клавиатуру.
- Пользовательский профиль в Windows лежит в `%LOCALAPPDATA%\ParserMaps`. Для воспроизводимых запусков есть `PARSER_MAPS_HOME`. Сохраняй реальную историю и настройки пользователя. В публичный репозиторий входят обезличенные фикстуры и разрешённые справочники. Локальные БД, сырые данные, экспорты, журналы, профили, ключи и приватные модули обрабатываются по [правилам репозитория](CLAUDE.md).

## Запуск, проверка и упаковка

Целевая среда — Windows Python 3.12. Из WSL работай в текущем корне репозитория и запускай Windows `uv.exe`. При отсутствии команды в `PATH` используй путь к установленному Windows uv. Команды для обычной проверки из WSL:

```bash
uv.exe sync
uv.exe run python -m parser_maps
uv.exe run ruff check .
uv.exe run mypy src
uv.exe run pytest -q --basetemp build/pytest-agent
```

После свежего клона могут понадобиться `uv.exe run python -m playwright install chromium` и `uv.exe run python tools/build_geo.py`. Для точечной проверки используй `tests/unit/test_ui_smoke.py`, `tests/unit/test_country_search.py`, `tests/unit/test_geo.py`, `tests/unit/test_hybrid.py` и `tests/unit/test_storage.py` по соответствующему участку. Обычный прогон исключает тесты `live`. Для проверки реального оформления запусти GUI в Windows или передай `QT_QPA_PLATFORM=windows` через `WSLENV`. [Команды и проверочные сценарии](docs/IMPLEMENTATION_GUIDE.md#как-проверять-изменения)

Windows-сборка запускается через `packaging\build.bat`. Основной артефакт — вся папка `dist/ParserMaps`. Установщик `dist/ParserMaps-Setup.exe` создаётся отдельно с помощью Inno Setup. Если пользователь просит подтянуть изменения в основную версию, проверь запуск новой папки приложения. Для замены открытый экземпляр должен освободить файлы. Если запрошен установщик, проверь также, что он упакован из новой папки. [Порядок сборки и диагностика](docs/IMPLEMENTATION_GUIDE.md#сборка-для-windows-и-диагностика)

Обновляй подходящий документ из [оглавления `docs`](docs/README.md), когда задача меняет рабочий сценарий, модель данных, проверку или сборку. При передаче результата укажи, какие проверки прошли и какую сборку действительно обновил.
