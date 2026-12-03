# Validate result

## Goal

Confirm that the SQL is executable and that its returned rows, values, cardinality, and shape satisfy the original question.

## Inputs

- Candidate SQL from 03-construct-query
- Database schema, data, and intermediate evidence
- Original query requirements from 01-parse-request

## Steps

1. Execute the candidate SQL with `db_query` and inspect errors, returned column names, row count, representative values, and result shape. Treat parsing or execution success alone as insufficient; this step is complete when the result is recorded and its shape is compared with the requested output.
2. If execution fails, returns an unexpected zero-row result, or conflicts with an intermediate observation, use `db_query` for a focused diagnostic of the disputed predicate, join, literal, date boundary, or identity column. Replace the unsupported assumption and rerun the candidate; this step is complete when the disputed condition has direct supporting evidence.
3. Validate the requested entity grain by comparing raw rows and distinct counts for competing identity keys with `db_query`. Inspect repeated names or IDs where relevant, and exclude null identities when the result counts entities; this step is complete when the selected key is justified.
4. Independently check boundary-sensitive calculations, especially elapsed-time floors and calendar-day filters. Inspect endpoint values and use half-open ranges or integer arithmetic where appropriate; this step is complete when the boundary result agrees with the independent calculation.
5. Audit the final output against the query plan: preserve required zero-result entities, handle nulls, apply the requested tie behavior, use the exact output column order, and make ordering and formatting deterministic where required. This step is complete when every requirement has a corresponding verified SQL expression and result check.

## Rules

- Check precision-sensitive arithmetic independently; do not trust floating-point date arithmetic at a flooring boundary. e.g. integer epoch-second subtraction divided by 60 avoids losing a whole minute.
- Preserve required entities with no matches and requested tie behavior during validation. e.g. verify left-joined zero counts and dense ranks rather than checking only nonempty rows.

## References

- Execution status, semantic validity, cardinality, and output shape are separate checks. A query can execute while a predicate returns no intended rows, duplicates inflate a count, or columns are ordered incorrectly.
- Identity columns have task-dependent meanings and must be compared empirically. A UUID may identify a printing record while another identifier identifies the entity across printings; repeated result rows may likewise require distinct person or driver IDs.
- Storage representation controls valid predicates and diagnostics. A comma-separated text list cannot be passed to JSON functions, and categorical values or padded identifiers must be tested exactly as stored.
- Calendar boundaries should use half-open ranges, and elapsed whole-unit calculations should use integer epoch arithmetic when flooring matters.

## Cases

- When the candidate returns a database error or an unexpected zero-row result: isolate the failing expression with a focused `db_query`, inspect the stored representation, replace the unsupported condition, and rerun the full query. e.g. switch from a JSON-membership test to a delimiter-aware text test when the column contains comma-separated values.
- When multiple identifiers produce different counts: compare raw rows and distinct values for each candidate key, then use the key matching the question's entity grain and exclude null identities where required. e.g. choose a card-level identity instead of a printing UUID when printings repeat.
- When a date or elapsed-time result lies on a boundary: inspect endpoint values and rerun with a half-open date range or integer epoch arithmetic; do not accept a floating-point cast without comparison.
- When a name, code, or event label is non-unique or stored differently from the prompt: validate the exact literal and resolve missing scope through the documented relationship before accepting the rows.
- When the result includes ties, expected zero groups, or a strict output schema: inspect ranks, absent groups, aliases, column order, and deterministic ordering explicitly rather than relying on a displayed sample.

## Output

- Final validated SQL query in the requested output shape, with corrected logic or a clear statement when required evidence is unavailable

## Check

The stage passes only when the candidate executes without errors, every non-obvious predicate and join has focused support, entity cardinality matches the requested grain, boundary calculations have an independent check, and final rows satisfy zero preservation, tie handling, null handling, column order, and formatting requirements. If a query-logic check fails, return to `03-construct-query`; if the failure is caused by an unverified schema or stored value, return to `02-map-schema-and-values`.
