# Parse request

## Goal

Create an unambiguous query plan that captures exactly what the question asks for and at what level of detail.

## Inputs

- Natural-language question
- No prior stage output

## Steps

1. Extract the requested entities, measures, filters, relationships, grouping grain, deduplication key, null behavior, ranking or tie behavior, date boundaries, and output columns before writing SQL. Mark whether the question asks for physical rows or distinct entities. Done when every phrase that can affect SQL has a corresponding plan item.
2. Resolve each scope phrase against the question's definition and assign it to a source table or relationship; do not add a merely related table without evidence that it defines the requested concept. Done when every predicate and join has a stated semantic purpose.
3. Record the required output order and presentation semantics separately from the computation, including aliases, rounding, rank type, and deterministic tie-breakers. Done when the plan can be compared column-by-column with the requested answer shape.
4. Flag assumptions that must be checked during schema/value mapping, such as event name versus circuit name, country association, literal spelling, identifier padding, list representation, and the identity represented by a key. Done when unresolved ambiguities are explicit rather than silently encoded in SQL.

## Rules

- Treat counting language as a data-grain requirement, not as prose. Why: counting result rows can inflate a count when one person or entity appears repeatedly. Repair: state the distinct entity key in the plan and use it for grouping/counting. e.g. recurring runners-up are counted by distinct driver identity, while repeated printings are counted by a card-level identity.
- Use only sources justified by the requested definition. Why: joining every related table can broaden a metric beyond its meaning. Repair: identify the exact source fields that express the concept and exclude adjacent sources unless the question requires them. e.g. external counterparties defined by transaction bank/account fields do not automatically include order destinations.
- Preserve explicit output order. Why: a semantically correct aggregation can still have the wrong result schema when columns are rearranged. Repair: copy the requested sequence into the plan and carry it into the final select list. e.g. a request for score, name, nationality is not equivalent to name, nationality, score.
- Do not substitute a plausible proxy for an explicitly named scope. Why: event names, circuits, display names, and short codes may identify different or multiple records. Repair: flag the exact requested label and the relationship needed to disambiguate it. e.g. an event named for a Grand Prix should not silently become a circuit-name filter.

## References

- Entity grain is the level at which the requested thing is counted or compared; physical rows may represent repeated observations or printings. e.g. a driver can have multiple second-place results, and a card can have multiple language printings.
- Scope predicates may require relationship evidence rather than a single display field. e.g. a short team name can require association through matches to the requested country.
- Stored values and formats are not established at this stage; exact literals, leading zeros, delimited-list handling, and date representation are validation questions to carry forward. e.g. a human-facing identifier may correspond to a padded stored code, and a list-looking field may be comma-separated text rather than JSON.
- Output semantics include ordering and tie policy. e.g. dense ranking gives tied values the same rank without gaps, while a score-first select list must remain score-first even if the joins are organized differently.

## Cases

- When the question asks for distinct people, cards, accounts, or other entities rather than records: name the identity column or candidate identity keys and require a later validation of which key represents that entity. e.g. distinguish a printing identifier from an oracle-level card identifier.
- When a metric is defined through a particular table or field: restrict the plan to that source even if another table contains a superficially similar value. e.g. count transaction partner accounts rather than combining transaction and order counterparties.
- When a display name, short code, or event wording may be ambiguous: add the relationship or exact-name check needed to resolve it instead of choosing a proxy. e.g. constrain a team with the requested country association, or filter the race event name rather than its circuit.
- When the request specifies a calendar day, boundary, or elapsed whole-unit calculation: record the half-open day interval and the requested integer-floor behavior for the construction stage. e.g. use the interval from midnight on the stated date up to, but not including, the next date.
- When the request specifies ties, zero-valued entities, or output order: record these as independent requirements rather than assuming the aggregate's default behavior. e.g. retain all users tied at maximum views and preserve explicitly requested score/name/nationality order.

## Output

- Structured query requirements: entities, filters, measures, grouping grain, deduplication, ordering, null handling, and output shape

## Check

Before handing off, verify that the plan contains: the target entity and identity grain; every filter and its semantic source; required joins and scope relationships; aggregation and grouping level; deduplication and null behavior; date or boundary semantics; ranking and tie policy; and the exact output columns and order. For each assumption, record what schema/value check must resolve it. If any item is missing or a scope is inferred from an adjacent source, return to 01-parse-request and repair the plan before schema mapping.
