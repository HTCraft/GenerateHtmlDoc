# GenerateHtmlDoc

Генератор HTML-документации структуры базы данных **Microsoft SQL Server**.
Решение состоит из SSIS-пакета, который запускает Python-скрипт; скрипт читает системные каталоги БД
(`sys.*`) и формирует один самодостаточный HTML-файл со структурой всех таблиц: поля, типы, ключи, связи,
индексы и описания (`MS_Description`).

| Технология | Роль в проекте |
|---|---|
| **SSIS** (проект `GenerateHtmlDoc`, пакет `RunPython.dtsx`) | Оркестрация: хранит параметры запуска, вызывает Python, фиксирует результат |
| **C#** (Script Task внутри пакета) | Запуск `python.exe` как дочернего процесса, передача аргументов, перехват stdout/stderr |
| **Python 3.12 + pyodbc** (`PythonLoader/PythonLoader.py`) | Чтение метаданных SQL Server и генерация HTML |
| **SQL Server** (по умолчанию БД `AdventureWorksDW2019`) | Источник метаданных |

---

## 1. Как это работает

```mermaid
flowchart LR
    A["SSIS: RunPython.dtsx<br/>(переменные User::*)"] --> B["C# Script Task<br/>Process.Start"]
    B -->|"аргументы командной строки"| C["python.exe<br/>PythonLoader.py"]
    C -->|"ODBC, запросы к sys.*"| D[("SQL Server")]
    C --> E["ExportPath\DatabaseName.html"]
    C -.->|"stdout / stderr, код возврата"| B
    B -.->|"User::PythonOutput<br/>User::PythonError"| A
```

1. Пакет `RunPython.dtsx` содержит один элемент — **Script Task** «Run Python Script» (C#, VSTA 15, .NET Framework 4.7).
2. Script Task читает переменные пакета и формирует командную строку:
   `<ScriptFile> <ServerName> <DatabaseName> <UserName> <Password> <ExportPath>`.
3. Запускается `python.exe` (`UseShellExecute=false`, без окна, рабочий каталог = `User::WorkingPath`).
   stdout/stderr сохраняются в `User::PythonOutput` / `User::PythonError`.
   Если код возврата процесса `!= 0` — задача завершается с ошибкой (`DTSExecResult.Failure`).
4. `PythonLoader.py` подключается к SQL Server через ODBC (SQL-аутентификация), для каждой таблицы
   (`sys.tables`) собирает колонки, первичный ключ, внешние ключи, индексы и описания,
   после чего пишет файл **`<ExportPath><DatabaseName>.html`**.

### Что попадает в HTML
- навигация-«облако» по всем таблицам (`schema.table`);
- карточка таблицы: описание, поля (имя, тип в читаемом виде, `NULL`, описание, метки `PK` / `IDENTITY` / `COMPUTED`, ссылки `FK → schema.table.column`);
- индексы: тип, список полей (с `DESC` и `INCLUDE`), свойства (`PK`, `UNIQUE`, `CLUSTERED`, `FILTERED`, `COLUMNSTORE`, `UNIQUE CONSTRAINT`);
- якорные ссылки на таблицы и поля (по клику переходят к нужному месту).

> Обрабатываются **только таблицы**. Представления, процедуры, функции, триггеры, CHECK/DEFAULT-ограничения не выгружаются.

---

## 2. Структура репозитория

```
GenerateHtmlDoc.sln                  # решение Visual Studio (SSIS + Python-проект)
├── GenerateHtmlDoc/                 # SSIS-проект (модель развёртывания: Project, цель: SQL Server 2019)
│   ├── GenerateHtmlDoc.dtproj
│   ├── RunPython.dtsx               # единственный пакет, содержит C# Script Task
│   ├── Project.params               # параметры проекта (пусто)
│   ├── bin/Development/*.ispac      # артефакт сборки для развёртывания в SSISDB
│   ├── obj/                         # временные файлы сборки
│   └── .venv/                       # виртуальное окружение Python 3.12 (с pyodbc 5.3.0)
├── PythonLoader/                    # Python-проект (Visual Studio Python Tools)
│   ├── PythonLoader.py              # основной скрипт
│   ├── PythonLoader.pyproj
│   └── env/                         # виртуальное окружение Python 3.9 (устарело, не используется)
└── Export/                          # каталог результата (в архиве отсутствует — создать вручную)
```

---

## 3. Требования

| Компонент | Версия / примечание |
|---|---|
| ОС | **Windows** (SSIS, VSTA и `*.pyd`/`*.exe` в окружениях — только Windows) |
| Visual Studio | 2019 или 2022 с рабочей нагрузкой «Разработка на Python» (для `PythonLoader.pyproj`) |
| Расширение **SQL Server Integration Services Projects** | для открытия `.dtproj` (пакет сохранён версией 16.0.5467.0, цель сборки — SQL Server 2019) |
| Python | **3.12** (64-bit), по умолчанию `C:\Program Files\Python312\python.exe` |
| Python-пакеты | `pyodbc` (в `.venv` установлена 5.3.0) |
| ODBC-драйвер | **ODBC Driver 17 for SQL Server** (имя драйвера прописано в коде) |
| SQL Server | Доступный по сети экземпляр, SQL-логин с правами чтения метаданных |

---

## 4. Настройка среды разработки

### 4.1. Python и зависимости

> ⚠️ SSIS запускает тот интерпретатор, который указан в `User::PythonExec` (по умолчанию — **глобальный**
> `C:\Program Files\Python312\python.exe`), а **не** `.venv` проекта. Поэтому `pyodbc` должен быть установлен
> именно в этот интерпретатор — либо в `PythonExec` нужно прописать путь к `python.exe` из виртуального окружения.

**Вариант A — глобальный интерпретатор (как в проекте по умолчанию):**
```bat
"C:\Program Files\Python312\python.exe" -m pip install pyodbc
```

**Вариант B — виртуальное окружение (рекомендуется):**
```bat
cd GenerateHtmlDoc
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install pyodbc
```
После этого укажите в переменной `User::PythonExec` значение
`"<путь_к_репозиторию>\GenerateHtmlDoc\.venv\Scripts\python.exe"`.
(Окружения из архива создавались в другом каталоге — `...\repos\GetDatabaseStructure\.venv` — и при переносе
на другой путь работать не будут, их нужно пересоздать.)

Проверка:
```bat
python -c "import pyodbc; print(pyodbc.version); print([d for d in pyodbc.drivers() if 'SQL Server' in d])"
```
В списке должен присутствовать `ODBC Driver 17 for SQL Server`.

### 4.2. ODBC-драйвер
Установите *Microsoft ODBC Driver 17 for SQL Server* (x64). Если используется Driver 18 — измените строку
`DRIVER={ODBC Driver 17 for SQL Server}` в `PythonLoader.py` (в Driver 18 шифрование включено по умолчанию,
для самоподписанных сертификатов добавьте `TrustServerCertificate=yes;`).

### 4.3. Права в SQL Server
Логину нужен доступ к целевой БД и право видеть метаданные (минимум `VIEW DEFINITION`, например, роль `db_datareader`
+ `VIEW DEFINITION` на БД). Без него таблицы и колонки в `sys.*` будут отображаться неполностью.
Сервер должен принимать SQL-аутентификацию и TCP-подключения (по умолчанию порт 1433).

### 4.4. Каталог результата
Создайте каталог `Export` в корне репозитория (его нет в архиве, хотя решение на него ссылается).
Путь к нему должен **заканчиваться на `\`** — имя файла просто дописывается к строке.

### 4.5. Открытие решения
1. Откройте `GenerateHtmlDoc.sln` в Visual Studio.
2. Проект `GenerateHtmlDoc` собирается в конфигурации **Development**. Для открытия Script Task потребуется VSTA (устанавливается вместе с расширением SSIS).
3. Проект `PythonLoader` использует интерпретатор `Global|PythonCore|3.12`.

---

## 5. Конфигурация (переменные пакета `User::*`)

Все настройки хранятся в переменных пакета `RunPython.dtsx` (вкладка *Variables* в дизайнере).
**Значения по умолчанию в репозитории — машинно-зависимые и учебные; их необходимо заменить.**

| Переменная | Тип | Значение в репозитории | Назначение |
|---|---|---|---|
| `PythonExec` | String | `"C:/Program Files/Python312/python.exe"` | Интерпретатор (значение хранится в кавычках, т.к. путь содержит пробел) |
| `ScriptFile` | String | `C:\Users\Professional\source\repos\GenerateHtmlDoc\PythonLoader\PythonLoader.py` | Полный путь к скрипту |
| `WorkingPath` | String | `c:/Users/Professional/source/repos/GetDatabaseStructure/` | Рабочий каталог процесса. **Должен существовать**, иначе запуск процесса завершится ошибкой. Указывает на старое имя репозитория — исправьте |
| `ServerName` | String | `127.0.0.1,1433` | Сервер и порт (`host,port` или `host\instance`) |
| `DatabaseName` | String | `AdventureWorksDW2019` | Документируемая БД; также определяет имя выходного файла |
| `UserName` | String | `user` | SQL-логин |
| `Password` | String | `pass` | Пароль (см. раздел «Безопасность») |
| `ExportPath` | String | `C:\Users\Professional\source\repos\GenerateHtmlDoc\Export\` | Каталог результата, **с завершающим `\`** |
| `PythonOutput` | String | *(пусто)* | Выход: stdout скрипта |
| `PythonError` | String | *(пусто)* | Выход: stderr скрипта |

Порядок аргументов, которые получает `PythonLoader.py` (`sys.argv`):

| № | Аргумент | Переменная |
|---|---|---|
| 1 | сервер | `ServerName` |
| 2 | база данных | `DatabaseName` |
| 3 | логин | `UserName` |
| 4 | пароль | `Password` |
| 5 | каталог экспорта | `ExportPath` |

> Аргументы передаются **без кавычек**: пути и значения с пробелами (а также пароли со спецсимволами
> командной строки) будут «разорваны». Используйте пути без пробелов либо доработайте формирование `Arguments` в Script Task.

---

## 6. Запуск

### 6.1. Только Python (быстрая проверка, без SSIS)
```bat
cd PythonLoader
python PythonLoader.py "127.0.0.1,1433" AdventureWorksDW2019 sa_login sa_password "C:\path\to\Export\"
```
Ожидаемый вывод:
```
Подключение установлено. Извлечение метаданных...
Обработка таблицы dbo.DimAccount...
...
Готово! Файл C:\path\to\Export\AdventureWorksDW2019.html создан.
```
> В PowerShell завершающий `\` перед закрывающей кавычкой может экранировать её — используйте путь вида `"C:\path\to\Export\\"` или переменную.

### 6.2. Из Visual Studio (SSIS)
1. Откройте `RunPython.dtsx`, проверьте/исправьте переменные (раздел 5).
2. ПКМ по пакету в *Solution Explorer* → **Execute Package** (или F5).
3. После выполнения смотрите окно *Output* / *Progress*; результат — файл в `ExportPath`.

### 6.3. Из командной строки (`dtexec`)
```bat
dtexec /File "GenerateHtmlDoc\RunPython.dtsx" ^
  /Set "\Package.Variables[User::ServerName].Value";"127.0.0.1,1433" ^
  /Set "\Package.Variables[User::DatabaseName].Value";"AdventureWorks2019" ^
  /Set "\Package.Variables[User::UserName].Value";"my_login" ^
  /Set "\Package.Variables[User::Password].Value";"my_password" ^
  /Set "\Package.Variables[User::ExportPath].Value";"C:\Export\"
```
Так один и тот же пакет можно запускать для разных баз без правки проекта.

### 6.4. Развёртывание в каталог SSISDB / SQL Server Agent
1. Соберите проект (конфигурация **Development**) — получится `GenerateHtmlDoc\bin\Development\GenerateHtmlDoc.ispac`.
2. Разверните его через *Integration Services Deployment Wizard* (`isdeploymentwizard.exe`) или ПКМ по проекту → **Deploy**.
3. Создайте задание SQL Server Agent с шагом типа *SQL Server Integration Services Package*. Переопределить значения переменных можно на вкладке *Advanced → Property Overrides*
   (путь вида `\Package.Variables[User::DatabaseName].Value`).
4. На сервере SSIS должны быть установлены Python и `pyodbc`, а учётная запись службы агента должна иметь доступ к `ScriptFile`, `WorkingPath` и `ExportPath`.

### 6.5. Результат
Файл `<ExportPath><DatabaseName>.html` (например, `Export\AdventureWorksDW2019.html`) — открывается в любом браузере.
Для корректного оформления браузеру нужен доступ в интернет: стили и скрипты Bootstrap 5.3.3 подключаются с CDN `cdn.jsdelivr.net`,
иконки — с `icons.getbootstrap.com`.

---

## 7. Устранение неполадок

| Симптом | Вероятная причина и решение |
|---|---|
| `ModuleNotFoundError: No module named 'pyodbc'` | `pyodbc` не установлен в интерпретаторе из `PythonExec` (см. 4.1) |
| `Data source name not found and no default driver specified` / `IM002` | Не установлен *ODBC Driver 17 for SQL Server* или имя драйвера в коде не совпадает с установленным |
| `Login timeout expired` / `08001` | Сервер/порт недоступны, не включён TCP/IP, блокирует брандмауэр (таймаут подключения — 5 с) |
| `Login failed for user` / `28000` | Неверный логин/пароль либо на сервере отключена SQL-аутентификация |
| `Ошибка: [Errno 2] No such file or directory` | Каталог `ExportPath` не существует — создайте его |
| Файл называется неверно, например `ExportAdventureWorksDW2019.html` | В `ExportPath` отсутствует завершающий `\` |
| Script Task: *«The directory name is invalid»* | `WorkingPath` указывает на несуществующий каталог |
| `IndexError: list index out of range` | Передано меньше 5 аргументов |
| Пакет «успешен», но файла нет | См. раздел 8, п. 1 — скрипт скрывает часть ошибок за кодом возврата 0; смотрите `User::PythonOutput` |
| HTML открывается без оформления | Нет доступа к CDN (интернет/прокси) |

---

## 8. Известные ограничения и рекомендации по доработке

Выявлены при анализе кода (пункты 1–4 воспроизведены тестовым запуском скрипта с заглушкой `pyodbc`).

1. **Ошибки не приводят к сбою пакета.** В `main()` любое исключение после успешного подключения перехватывается и выводится
   в консоль, а процесс завершается с кодом `0`. SSIS считает такой запуск успешным, хотя файл не создан.
   *Решение:* добавить `sys.exit(1)` в блок `except`.
2. **Ошибка в блоке `finally`.** Если подключение не удалось, переменная `conn` не определена, и `if conn:` вызывает
   `UnboundLocalError` (код возврата 1 получается «случайно»). *Решение:* `conn = None` перед `try`.
3. **Нет проверки аргументов.** Запуск без аргументов даёт строку подключения `SERVER=None`; при 1–4 аргументах — `IndexError`.
   *Решение:* проверять `len(sys.argv) == 6` и выводить подсказку по использованию.
4. **Заголовок HTML зашит в шаблон:** всегда «Структура базы данных AdventureWorksDW2019», даже при выгрузке `AdventureWorks2019`.
   *Решение:* подставлять `DATABASE` в `<title>` и `<h1>`.
5. **Безопасность учётных данных.** Логин и пароль лежат в пакете открытым текстом (в репозитории) и передаются в командной строке
   (видны в списке процессов). *Решение:* параметры проекта с признаком *Sensitive*, переменные окружения либо Windows-аутентификация
   (`Trusted_Connection=yes`) вместо SQL-логина. Не храните реальные пароли в Git.
6. **Командная строка без кавычек** — см. примечание в разделе 5.
7. **Мелкие недочёты шаблона HTML:** класс `badge-pk` не имеет стилей (метка `PK` выглядит как обычный бейдж); подключён лишний
   `/assets/js/color-modes.js` (даёт 404, на работу не влияет); в `fetch_foreign_keys` остаётся неиспользуемая переменная `ref_full`.
8. **Гигиена репозитория.** В архиве лежат два виртуальных окружения (~33 МБ: `GenerateHtmlDoc/.venv`, `PythonLoader/env`), которых нет в `.gitignore`,
   а также артефакты сборки. Рекомендуется добавить в `.gitignore` строки `.venv/`, `env/`, `Export/*.html` и создать `requirements.txt`
   (`pyodbc`). Конфигурации и пути вынести из пакета в параметры.
9. **Покрытие метаданных** ограничено таблицами; при необходимости расширьте запросы (`sys.views`, `sys.procedures`, `sys.check_constraints` и т.д.).
