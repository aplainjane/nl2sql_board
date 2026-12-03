# Map schema values

## Goal

Ground every part of the query plan in verified schema structure and observed data values.

## Inputs

- Database schema and representative data
- Output of 01-parse-request

## Steps

1. Read the relevant schema with `db_schema` before planning joins, then use `db_columns` on each candidate table to confirm column meanings, types, keys, and documented formats. Record the table and column for every requested entity, filter, and join key. Done when each plan item has an observed source or is explicitly unresolved.
2. Inspect representative values with `db_query`; when a categorical, identifier, or list-like value is unfamiliar, call `profile_column` before relying on it. Capture exact literals, null and blank behavior, casing, padding, and date/time format rather than paraphrasing the prompt. Done when every nontrivial predicate has an observed stored form.
3. Test the physical representation of list-like fields before selecting SQL functions. If samples show delimited text, document delimiter-aware matching and do not apply JSON or table-valued JSON functions. Done when the mapping states the representation and a safe membership predicate.
4. Validate scope and relationships when a display name, short code, or event label may be non-unique. Use focused `db_query` probes through the relationship that supplies the missing scope, and map the resulting key or exact event literal. Done when the intended entity is uniquely identified or ambiguity is reported.
5. Check the requested entity grain by comparing candidate identity columns and cardinalities with `db_query` before finalizing the map. Distinguish print-level identifiers from card-level identifiers and result rows from distinct people. Done when the map names the deduplication key and excludes null identities where necessary.
6. Assemble the validated field map with join keys, exact literals, normalization rules, storage notes, and unresolved risks, and pass it to the next stage. Do not draft final SQL here beyond diagnostic probes. Done when another agent could construct predicates and joins without guessing.

## Rules

- Treat observed storage representation as authoritative; never infer JSON, numeric, or normalized storage from conceptual meaning. Why: assuming JSON for a comma-separated field can cause malformed-data failures. Repair: inspect samples and use delimiter-aware text matching when the field is plain text. e.g. a value such as `Artifact,Creature` is text, not a JSON array.
- Preserve exact categorical literals from the database, including prefixes, wording, and case. Why: shortening a status label can turn a valid-looking filter into zero rows. Repair: profile or query the value distribution and use the exact stored literal. e.g. use a full stored status such as `Breakfast Provision 2`, not an abbreviated label.
- Preserve identifier formatting and normalize only from observed evidence. Why: a leading zero or other padding can prevent a prompt-shaped value from matching. Repair: inspect the stored key and record whether to compare padded text or use a justified cast. e.g. a stored code may be `01611920113902`.
- Do not treat a short name or code as unique without checking its scope. Why: filtering only by a short name and date can select multiple entities. Repair: resolve it through the relevant country, competition, or other relationship and record the resulting key. e.g. constrain a team through its association with the requested country.
- Map the requested entity, not merely the physical row. Why: print rows and repeated results can inflate counts. Repair: compare candidate identity cardinalities and select the identity matching the question. e.g. use an oracle-level card identity rather than a printing UUID, or distinct driver IDs rather than result rows.
- Do not add related tables or sources merely because they look relevant. Why: an adjacent source can change the metric definition. Repair: map each metric to the prompt's explicit definition and retain only supported sources. e.g. external payment partners may come from transaction bank/account fields without including order destinations.
- Treat contradictory samples, zero rows, and execution errors as blocking evidence. Why: repeating an unvalidated predicate can preserve the original failure. Repair: isolate the disputed condition with a focused probe, update the map, and rerun the diagnostic.

## References

- `db_schema` is the source for table definitions, declared columns, keys, and types; `db_columns` supplies documented meanings and formats. Use both before choosing a join or predicate.
- `db_query` is the source for representative rows, value distributions, relationship checks, and identity comparisons. Keep diagnostic queries narrow enough to distinguish competing interpretations, such as exact status versus substring or UUID versus oracle ID.
- `profile_column` profiles one column's stored values and frequencies and is preferred for unfamiliar categorical, identifier, or list-like fields before filtering on them. e.g. profile status, location, or type columns to discover actual spellings and delimiters.
- Join keys must be observed rather than guessed. e.g. a school record may join a related funding table on a padded code, foreign card data may join on a printing UUID, and team attributes may join on a team API identifier.
- A calendar-day requirement is a semantic boundary, not merely a prefix suggestion; map the stored timestamp format so the later query can use a half-open day range. e.g. map values from the start of a date through, but not including, the next date.

## Cases

- When a list-like field is stored as delimited text rather than JSON: document the delimiter and plan exact token-boundary matching instead of JSON parsing. e.g. match `Artifact` as a whole token in `Artifact`, `Artifact,Creature`, or `Creature,Artifact`.
- When the prompt's literal is abbreviated, translated, or otherwise different from storage: search or profile the column and use the exact observed value. e.g. map a provision status to its full stored label.
- When an identifier has padding or mixed text/numeric forms: retain the observed representation and document a safe comparison strategy. e.g. compare a padded code as text, or explicitly cast it only after checking database behavior.
- When a short name maps to multiple entities: resolve the missing scope through the relationship named by the request, not by selecting an arbitrary row. e.g. identify the team associated with the requested country through match or membership data.
- When the question names an entity rather than rows: compare identity columns and map the correct deduplication key before construction. e.g. distinguish card UUIDs from oracle IDs, or repeated second-place results from distinct drivers.
- When a metric has an explicit source definition despite nearby tables: exclude the nearby source unless the definition requires it. e.g. count transaction counterparties without adding order destinations.

## Output

- Validated mapping from requested concepts to tables, columns, joins, literals, types, and storage representations

## Check

- Confirm every requested field, filter, join, and output entity has a mapped table and column.
- Confirm each unfamiliar literal and identifier format was observed in data, including padding, exact wording, nulls, and case.
- Confirm list-like storage was tested before choosing JSON or text operations.
- Confirm ambiguous names and codes were disambiguated through the required relationship.
- Confirm the identity or deduplication key matches the question's entity grain and is not silently replaced by a row identifier.
- Rerun focused `db_query` diagnostics for any zero-row, duplicate, or conflicting result; do not advance with an unresolved contradiction.

If any check fails, return to `02-map-schema-and-values` and update the field map; if the issue is a missing semantic requirement rather than a database fact, return to `01-parse-request`.
