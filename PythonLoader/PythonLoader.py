import sys
import html
import pyodbc
from collections import defaultdict, OrderedDict

SERVER = None
DATABASE = None
USERNAME = None
PASSWORD = None
EXPORTPATH = None

if len(sys.argv) > 1:
    SERVER = sys.argv[1]   
    DATABASE = sys.argv[2]   
    USERNAME = sys.argv[3]   
    PASSWORD = sys.argv[4]   
    EXPORTPATH = sys.argv[5]   
     # print(f"Получены параметры: {param1}, {param2}")
# else:
    # print("Не передано ни одного параметра")

conn_str = (
    "DRIVER={ODBC Driver 17 for SQL Server};"
    f"SERVER={SERVER};"
    f"DATABASE={DATABASE};"
    f"UID={USERNAME};"
    f"PWD={PASSWORD};"
)

def get_connection():

    return pyodbc.connect(conn_str, timeout=5)

def fetch_tables(cursor):
    """Возвращает список таблиц (schema, table)"""
    cursor.execute("""
        SELECT s.name AS schema_name, t.name AS table_name
        FROM sys.tables t
        INNER JOIN sys.schemas s ON t.schema_id = s.schema_id
        ORDER BY s.name, t.name
    """)
    return cursor.fetchall()

def fetch_columns(cursor, schema, table):
    """Возвращает словарь с описанием колонок таблицы"""
    cursor.execute("""
        SELECT
            c.name AS column_name,
            ty.name AS type_name,
            c.max_length,
            c.precision,
            c.scale,
            c.is_nullable,
            c.is_identity,
            c.is_computed,
            ep.value AS description
        FROM sys.columns c
        INNER JOIN sys.types ty ON c.user_type_id = ty.user_type_id
        LEFT JOIN sys.extended_properties ep
            ON ep.major_id = c.object_id
            AND ep.minor_id = c.column_id
            AND ep.name = 'MS_Description'
        WHERE c.object_id = OBJECT_ID(?)
        ORDER BY c.column_id
    """, f'{schema}.{table}')
    columns = []
    for row in cursor.fetchall():
        col = {
            'name': row.column_name,
            'type': format_data_type(row.type_name, row.max_length, row.precision, row.scale),
            'nullable': bool(row.is_nullable),
            'identity': bool(row.is_identity),
            'computed': bool(row.is_computed),
            'description': row.description or ''
        }
        columns.append(col)
    return columns

def format_data_type(type_name, max_length, precision, scale):
    """Преобразует системный тип в читаемый формат (например, nvarchar(50))"""
    type_name = type_name.lower()
    if type_name in ('varchar', 'char', 'nvarchar', 'nchar', 'varbinary', 'binary'):
        if max_length == -1:
            return f"{type_name}(max)"
        elif type_name in ('nvarchar', 'nchar'):
            return f"{type_name}({max_length // 2})"
        else:
            return f"{type_name}({max_length})"
    elif type_name in ('decimal', 'numeric'):
        return f"{type_name}({precision},{scale})"
    elif type_name in ('datetime2', 'datetimeoffset', 'time'):
        return f"{type_name}({scale})"
    else:
        return type_name

def fetch_primary_keys(cursor, schema, table):
    """Возвращает список колонок первичного ключа"""
    cursor.execute("""
        SELECT c.name AS column_name
        FROM sys.indexes i
        INNER JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
        INNER JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
        WHERE i.is_primary_key = 1
          AND i.object_id = OBJECT_ID(?)
        ORDER BY ic.key_ordinal
    """, f'{schema}.{table}')
    return [row.column_name for row in cursor.fetchall()]

def fetch_foreign_keys(cursor, schema, table):
    """Возвращает словарь внешних ключей: имя -> список деталей"""
    cursor.execute("""
        SELECT
            fk.name AS fk_name,
            col.name AS column_name,
            ref_schema.name AS ref_schema,
            ref_table.name AS ref_table,
            ref_col.name AS ref_column
        FROM sys.foreign_keys fk
        INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
        INNER JOIN sys.columns col ON fkc.parent_object_id = col.object_id AND fkc.parent_column_id = col.column_id
        INNER JOIN sys.tables ref_table ON fkc.referenced_object_id = ref_table.object_id
        INNER JOIN sys.schemas ref_schema ON ref_table.schema_id = ref_schema.schema_id
        INNER JOIN sys.columns ref_col ON fkc.referenced_object_id = ref_col.object_id AND fkc.referenced_column_id = ref_col.column_id
        WHERE fk.parent_object_id = OBJECT_ID(?)
        ORDER BY fk.name, fkc.constraint_column_id
    """, f'{schema}.{table}')
    
    fks = defaultdict(list)
    for row in cursor.fetchall():
        fks[row.fk_name].append({
            'column': row.column_name,
            'ref_table': f"{row.ref_schema}.{row.ref_table}",
            'ref_column': row.ref_column
        })
    return fks

def fetch_indexes(cursor, schema, table):
    """Возвращает список индексов с деталями"""
    cursor.execute("""
        SELECT
            i.name AS index_name,
            i.type_desc AS index_type,
            i.is_primary_key,
            i.is_unique,
            i.is_unique_constraint,
            i.has_filter,
            i.filter_definition,
            c.name AS column_name,
            ic.key_ordinal,
            ic.is_descending_key,
            ic.is_included_column
        FROM sys.indexes i
        INNER JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
        INNER JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
        WHERE i.object_id = OBJECT_ID(?)
          AND i.name IS NOT NULL
        ORDER BY i.name, ic.key_ordinal, ic.index_column_id
    """, f'{schema}.{table}')
    
    indexes = OrderedDict()
    for row in cursor.fetchall():
        idx_name = row.index_name
        if idx_name not in indexes:
            indexes[idx_name] = {
                'name': idx_name,
                'type': row.index_type,
                'is_primary': bool(row.is_primary_key),
                'is_unique': bool(row.is_unique),
                'is_unique_constraint': bool(row.is_unique_constraint),
                'has_filter': bool(row.has_filter),
                'filter_definition': row.filter_definition or '',
                'columns': []  # список (имя, порядок, убывание, включённый)
            }
        indexes[idx_name]['columns'].append({
            'name': row.column_name,
            'ordinal': row.key_ordinal,
            'descending': bool(row.is_descending_key),
            'included': bool(row.is_included_column)
        })
    return list(indexes.values())

def fetch_table_description(cursor, schema, table):
    """Возвращает описание таблицы"""
    cursor.execute("""
        SELECT ep.value
        FROM sys.extended_properties ep
        WHERE ep.major_id = OBJECT_ID(?)
          AND ep.minor_id = 0
          AND ep.name = 'MS_Description'
    """, f'{schema}.{table}')
    row = cursor.fetchone()
    return row[0] if row and row[0] else ''

def generate_html(tables_data):
    """Генерирует полный HTML-документ на основе собранных данных"""
    def esc(s):
        return html.escape(str(s))

    html_parts = []
    html_parts.append("""<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Структура базы данных AdventureWorksDW2019</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <style>
        body { background-color: #f8f9fa; }
        .table-card { background: #fff; border-radius: 0.5rem; box-shadow: 0 0.125rem 0.25rem rgba(0,0,0,0.075); margin-bottom: 2rem; }
        .table-card .card-header { background-color: #fff; border-bottom: 1px solid #dee2e6; }
        .anchor-offset { scroll-margin-top: 70px; }
        .badge-null { background-color: #aaffff; color: #000; border: 1px solid #999999;}
        .badge-fk { background-color: #0d6efd; color: #fff; }
        .badge-idx { background-color: #6c757d; color: #fff; }
        .index-table th { font-size: 0.875rem; }
        .field-link { text-decoration: none; color: #0d6efd; }
        .field-link:hover { text-decoration: underline; }
    </style>
    <link rel="canonical" href="https://icons.getbootstrap.com/icons/check-circle/"><script src="/assets/js/color-modes.js"></script>
    <link rel="stylesheet" href="https://icons.getbootstrap.com/assets/font/bootstrap-icons.min.css"><link rel="stylesheet" href="https://icons.getbootstrap.com//assets/css/docs.css">
</head>
<body class="py-4">
    <div class="container">
        <h1 class="mb-4">Структура базы данных <span class="text-primary">AdventureWorksDW2019</span></h1>
        <div class="mb-5">
            <h5>Навигация по таблицам</h5>
            <div class="d-flex flex-wrap gap-2">
""")

    # Навигационные ссылки
    nav_links = []
    for schema, table, _, _, _, _, _ in tables_data:
        full_name = f"{schema}.{table}"
        nav_links.append(f'<a href="#{esc(full_name)}" class="btn btn-outline-secondary btn-sm">{esc(full_name)}</a>')
    html_parts.append('\n'.join(nav_links))
    html_parts.append("""
            </div>
        </div>
""")

    # Основные карточки таблиц
    for schema, table, description, columns, pk_columns, fks, indexes in tables_data:
        full_name = f"{schema}.{table}"
        table_id = esc(full_name)
        html_parts.append(f"""
        <div id="{table_id}" class="table-card card anchor-offset">
            <div class="card-header">
                <h2 class="h4 mb-1">{esc(full_name)}</h2>
                {f'<p class="text-muted small mb-0">{esc(description)}</p>' if description else ''}
            </div>
            <div class="card-body p-0">
                <h5 class="px-3 pt-3">Поля</h5>
                <div class="table-responsive">
                    <table class="table table-hover mb-0">
                        <thead class="table-light">
                            <tr>
                                <th style="width: 20%">Имя</th>
                                <th style="width: 20%">Тип данных</th>
                                <th style="width: 8%">NULL</th>
                                <th style="width: 27%">Описание</th>
                                <th style="width: 25%">Ключи и связи</th>
                            </tr>
                        </thead>
                        <tbody>
""")
        for col in columns:
            col_id = f"{table_id}.{esc(col['name'])}"
            # Определяем метки ключей
            badges = []
            if col['name'] in pk_columns:
                badges.append('<span class="badge badge-pk">PK</span>')
            # Собираем ссылки для внешних ключей
            fk_links = []
            for fk_name, fk_details in fks.items():
                for fk in fk_details:
                    if fk['column'] == col['name']:
                        ref_full = f"{fk['ref_table']}.{fk['ref_column']}"
                        fk_links.append(f'<a href="#{esc(fk["ref_table"])}" class="badge badge-fk text-decoration-none">FK → {esc(fk["ref_table"])}.{esc(fk["ref_column"])}</a>')
            if col['identity']:
                badges.append('<span class="badge bg-secondary">IDENTITY</span>')
            if col['computed']:
                badges.append('<span class="badge bg-info text-dark">COMPUTED</span>')
            
            keys_html = ' '.join(badges + fk_links) if badges or fk_links else '—'
            
            html_parts.append(f"""
                            <tr>
                                <td id="{col_id}" class="anchor-offset">
                                    <a href="#{col_id}" class="field-link fw-semibold">{esc(col['name'])}</a>
                                </td>
                                <td><code>{esc(col['type'])}</code></td>
                                <td>{'<i class="bi bi-check-circle"></i>' if col['nullable'] else ''}</td>
                                <td class="text-muted">{esc(col['description'] or '')}</td>
                                <td>{keys_html}</td>
                            </tr>
""")
        html_parts.append("""
                        </tbody>
                    </table>
                </div>
""")

        # Блок индексов
        html_parts.append("""
                <div class="px-3 pb-3 pt-2">
                    <h5>Индексы</h5>
""")
        if indexes:
            html_parts.append("""
                    <div class="table-responsive">
                        <table class="table table-sm table-bordered index-table">
                            <thead class="table-light">
                                <tr>
                                    <th>Имя</th>
                                    <th>Тип</th>
                                    <th>Поля</th>
                                    <th>Свойства</th>
                                </tr>
                            </thead>
                            <tbody>
""")
            for idx in indexes:
                # Формируем список полей с учётом включённых колонок
                key_columns = [c for c in idx['columns'] if not c['included']]
                included_columns = [c for c in idx['columns'] if c['included']]
                col_parts = []
                for c in key_columns:
                    direction = ' DESC' if c['descending'] else ''
                    col_parts.append(f'<a href="#{table_id}.{esc(c["name"])}" class="field-link">{esc(c["name"])}{direction}</a>')
                if included_columns:
                    col_parts.append('<span class="text-muted">INCLUDE: ' + ', '.join(f'<a href="#{table_id}.{esc(c["name"])}" class="field-link">{esc(c["name"])}</a>' for c in included_columns) + '</span>')
                columns_html = ', '.join(col_parts)
                
                props = []
                if idx['is_primary']:
                    props.append('<span class="badge badge-pk">PK</span>')
                if idx['is_unique']:
                    props.append('<span class="badge bg-warning text-dark">UNIQUE</span>')
                if idx['type'] == 'CLUSTERED':
                    props.append('<span class="badge bg-success">CLUSTERED</span>')
                elif idx['type'] == 'NONCLUSTERED':
                    props.append('<span class="badge bg-secondary">NONCLUSTERED</span>')
                if idx['has_filter']:
                    filter_text = esc(idx['filter_definition'] or '')
                    props.append(f'<span class="badge bg-info text-dark" title="Фильтр: {filter_text}">FILTERED</span>')
                if idx['type'] == 'CLUSTERED COLUMNSTORE' or idx['type'] == 'NONCLUSTERED COLUMNSTORE':
                    props.append('<span class="badge bg-dark">COLUMNSTORE</span>')
                if idx['is_unique_constraint']:
                    props.append('<span class="badge bg-light text-dark border">UNIQUE CONSTRAINT</span>')
                props_html = ' '.join(props) if props else '—'
                
                html_parts.append(f"""
                                <tr>
                                    <td><code>{esc(idx['name'])}</code></td>
                                    <td>{esc(idx['type'])}</td>
                                    <td>{columns_html}</td>
                                    <td>{props_html}</td>
                                </tr>
""")
            html_parts.append("""
                            </tbody>
                        </table>
                    </div>
""")
        else:
            html_parts.append('<p class="text-muted">Индексов нет (кроме возможной кучи).</p>')
        
        # Закрываем карточку
        html_parts.append("""
                </div>
            </div>
        </div>
""")

    html_parts.append("""
    </div>
    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>
""")
    return ''.join(html_parts)

def main():
    try:
        conn = get_connection()
        cursor = conn.cursor()
        print("Подключение установлено. Извлечение метаданных...")

        tables = fetch_tables(cursor)
        tables_data = []
        for schema, table in tables:
            print(f"Обработка таблицы {schema}.{table}...")
            columns = fetch_columns(cursor, schema, table)
            pk_columns = fetch_primary_keys(cursor, schema, table)
            fks = fetch_foreign_keys(cursor, schema, table)
            indexes = fetch_indexes(cursor, schema, table)
            description = fetch_table_description(cursor, schema, table)
            tables_data.append((schema, table, description, columns, pk_columns, fks, indexes))

        html_content = generate_html(tables_data)

        output_file = f'{EXPORTPATH}{DATABASE}.html'
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(html_content)
        print(f"Готово! Файл {output_file} создан.")

    except Exception as e:
        print(f"Ошибка: {e}")
    finally:
        if conn:
            conn.close()

if __name__ == '__main__':
    main()
