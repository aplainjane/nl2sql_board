---
name: schema-grounded-sql-querying
description: "A staged Skill for turning natural-language data questions into validated SQL queries grounded in an unfamiliar schema and its stored values."
---

# Schema-Grounded SQL Querying

## Purpose

Given a natural-language question and access to a database schema and representative data, produce a correct SQL query that matches the requested entities, filters, measures, grain, and output shape, after validating its assumptions and result.

## Rules

- Generalize from the request and database evidence; do not assume table names, column names, literals, or storage formats.
- Preserve the requested grain, deduplication, null behavior, ordering, and output shape.
- Validate schema and value assumptions before relying on them in SQL.
- Check the query and its result for errors, unexpected counts, duplicate identities, and mismatched values before finalizing.

## Flow

Read this file first, then each stage's file when that stage starts; a stage starts when every stage it Needs is done.

| Stage | Short | Task | Needs |
| --- | --- | --- | --- |
| [01-parse-request](stages/01-parse-request.md) | Parse request | Translate the natural-language question into explicit entities, filters, measures, grouping, deduplication, ordering, and output-shape requirements. | — |
| [02-map-schema-and-values](stages/02-map-schema-and-values.md) | Map schema values | Inspect the schema and representative data to map each requested concept to its actual table, column, literal, type, and storage representation. | 01-parse-request |
| [03-construct-query](stages/03-construct-query.md) | Construct query | Compose the SQL from the validated plan, using joins, predicates, aggregates, deduplication, null handling, ranking, and ordering appropriate to the requested grain. | 02-map-schema-and-values |
| [04-validate-result](stages/04-validate-result.md) | Validate result | Execute or otherwise check the constructed SQL against intermediate evidence and inspect errors, row counts, values, identity counts, and output shape before finalizing. | 03-construct-query |

## Output

- A validated SQL query in the exact output shape requested by the question, with any necessary concise qualification of assumptions or validation findings.
