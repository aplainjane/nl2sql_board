from skill_env import call_env
import re

def profile_column(args, context):
    table = args.get("table")
    column = args.get("column")
    if not isinstance(table, str) or not table.strip():
        return "missing table; call db_schema and provide an exact table name"
    if not isinstance(column, str) or not column.strip():
        return "missing column; call db_columns for the table and provide an exact column name"
    if len(table) > 128 or len(column) > 128:
        return "table and column names must be at most 128 characters"
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", table) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", column):
        return "table and column must be simple SQLite identifiers from db_schema/db_columns"
    table_sql = "\"" + table.replace("\"", "\"\"") + "\""
    column_sql = "\"" + column.replace("\"", "\"\"") + "\""
    sql = (
        "SELECT " + column_sql + " AS value, COUNT(*) AS row_count "
        "FROM " + table_sql + " GROUP BY " + column_sql + " "
        "ORDER BY row_count DESC, value LIMIT 30"
    )
    return call_env(context, "db_query", {"sql": sql, "limit": 30})
