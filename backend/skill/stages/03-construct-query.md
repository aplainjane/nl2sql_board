# Construct query

## Goal

Produce SQL whose logic and result shape implement the mapped request without introducing unintended row multiplication or filtering.

## Inputs

- Validated schema and value mapping from 02-map-schema-and-values
- Query requirements from 01-parse-request

## Steps

1. Translate the validated plan into one SQL statement. Select only the requested fields, in the requested order, and give computed fields explicit aliases. Use mapped join keys and exact literals rather than related labels or proxies. Done when every requested output, filter, relationship, and ordering requirement has a corresponding SQL expression.

1a. Establish the driving population from the validated source that defines the requested condition or measure before adding related joins. Add another table only when the plan explicitly requires its predicate, output, or relationship; otherwise, do not use it to restrict the population. Done when the candidate's base rows represent exactly the entities covered by the request, including entities that have no row in an adjacent table.

2. Build joins on validated keys. Compute independent one-to-many metrics at their own entity grain in CTEs or subqueries before joining them to the driving population. Use `LEFT JOIN` and `COALESCE` when entities with no related rows must remain with zero values. Done when no join multiplies another metric and required zero rows are preserved.
3. Encode predicates according to the observed storage representation. Use exact categorical literals, half-open ranges for calendar days, and delimiter-aware token predicates for comma-separated text instead of JSON functions. Done when each predicate matches the mapped format and scope.
4. Match every aggregate to the entity named by the request. Exclude null identity keys where appropriate, use `COUNT(DISTINCT ...)` when repeated physical records represent one entity, and use `DENSE_RANK` when ties share a rank without gaps. Done when grouping, identity, null, and ranking semantics agree with the plan.
5. Implement boundary-sensitive arithmetic with integer-safe operations. For elapsed whole minutes, subtract integer epoch seconds and divide by 60; protect zero denominators and apply requested rounding for ratios. Done when the expression has the requested floor or rounding behavior without floating-point boundary loss.
6. Call `db_query` to execute the candidate when the database is available. Inspect errors, returned columns, row counts, representative values, and output order. If anything is unexpected, isolate the disputed predicate, identity, join, or arithmetic with a focused query, revise the SQL, and rerun it. Done when the candidate executes and passes the checks below.

## Rules

- Count the requested real-world entity, not the easiest physical row. **Why:** printings, snapshots, and repeated results can represent one card, person, or driver. **Repair:** use the validated identity key with `COUNT(DISTINCT ...)` and exclude null identities when required. e.g. count one driver once despite repeated finishes, or one card across printings.
- Never apply a parser that contradicts the mapped column format. **Why:** delimited text is not JSON and JSON expansion can fail or silently miss values. **Repair:** use exact token-boundary predicates. e.g. match `Artifact` in an exact, first, middle, or last position of a comma-separated value.
- Let the source defining the requested predicate determine the population unless the plan explicitly requires an additional relationship. **Why:** joining a related table merely because the domain topic mentions it can silently discard qualifying source rows. **Repair:** count or aggregate directly from the validated source, and use a related table only for a stated filter, selected field, or validated relationship. e.g. count patients meeting laboratory conditions from the first Laboratory records without requiring an Examination row when no examination condition was requested.

- Follow the requested semantic label and output order literally. **Why:** a plausible proxy or convenient select-list order changes observable semantics. **Repair:** filter by the specified event/label and select columns in the stated order.
- Treat execution errors, contradictory samples, unexpected zeros, duplicate inflation, and wrong column order as blocking failures. **Why:** successful parsing does not establish semantic correctness. **Repair:** run a focused `db_query`, correct the assumption, and rerun.

## References

- Aggregation grain is determined by the requested entity, not necessarily the table row grain. e.g. a printing identifier and a cross-printing card identifier answer different questions.
- Independent metrics should be aggregated before being joined to the driving entity. e.g. transaction totals and loan counts are each computed per account before the account detail is joined.
- A half-open range `[day, next day)` captures one calendar day when timestamps include times. e.g. use `timestamp >= start AND timestamp < next_day`.
- Integer epoch-second subtraction followed by integer division avoids floating-point boundary errors when flooring elapsed minutes. e.g. `(unixepoch(end_ts) - unixepoch(start_ts)) / 60`.
- `DENSE_RANK` gives equal metric values the same rank without gaps.
- Aliases and select-list order are part of the observable output contract.

## Cases

- When the request counts entities represented by repeated rows: aggregate by the validated identity and exclude null identities as required. e.g. repeated finishes count once per driver.
- When a list-like field is delimited text: use token-boundary predicates rather than JSON expansion. e.g. recognize a token at any position in a comma-separated field.
- When a prompt value differs from its stored form: use the observed literal or normalized key. e.g. retain a longer status phrase or a leading-zero identifier.
- When a name or short code is not unique: add the mapped relationship that supplies the missing scope. e.g. constrain a same-named entity through its requested country association.
- When several one-to-many metrics are requested: compute each at entity grain, then left-join and coalesce missing metrics to zero.
- When a condition is defined by one table and a related table is not part of the condition: use the defining table as the driving population and leave the related table out of the restricting query. e.g. qualifying laboratory patients remain counted even if they have no Examination record.

- When an elapsed interval is near a unit boundary: avoid floating-point date differences and use integer epoch arithmetic.
- When the query executes but the result is suspicious: do not submit it; use `db_query` for a focused comparison of literals, identity cardinalities, date bounds, or output columns, then revise and rerun.

## Output

- Candidate SQL query implementing the requested selection, joins, transformations, aggregation, deduplication, and ordering

## Check

- The statement executes in the available SQLite environment.
- Every requested output column is present, explicitly aliased when computed, and in the requested order.
- Joins use validated keys and do not multiply independent aggregates.
- Filters use exact observed literals, representations, relationship scope, and half-open date bounds where applicable.
- Aggregates count the requested identity at the correct grain, with required null exclusion, zero preservation, tie behavior, and ordering.
- Date/time and ratio arithmetic has the requested floor or rounding behavior.
- `db_query` results have the expected column names, row shape, and diagnostic values. If a check fails, return to 02-map-schema-and-values for representation or relationship remapping, or revise this stage for SQL construction errors.
