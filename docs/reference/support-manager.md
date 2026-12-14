# Support Manager schema coverage

What the bundled plugin schema covers for Blesta's Support Manager plugin, and
what the upstream API does not document. Tracking issue:
[#108](https://github.com/jwogrady/blesta_sdk/issues/108).

## Source

Support Manager ships inside the Blesta release, not as a public
`blesta/plugin-*` repository. Its models are extracted from the PHP docblocks in
the Blesta 6.0.6 release (`tools/extract_plugin_schema.py --source`), the same
path as every other bundled plugin. The schema metadata records
`source_type: release_php_docblocks`, `blesta_version: 6.0.6` and
`plugin_versions.support_manager: 3.3.14`. Each model's `source` is the model
file inside the release, for example
`plugins/support_manager/models/support_manager_tickets.php`.

`category` and `http_method` on every method are **inferred** from the method
name prefix (`prefix_rules_v1`, declared in `metadata.inference`). They are not
upstream statements.

## Models

Model keys are the API path segments. A request goes to
`/support_manager.support_manager_tickets/getList.json`.

| Model key | Methods |
|---|---|
| `support_manager.support_manager_tickets` | 63 |
| `support_manager.support_manager_departments` | 32 |
| `support_manager.support_manager_staff` | 21 |
| `support_manager.support_manager_kb_articles` | 15 |
| `support_manager.support_manager_responses` | 14 |
| `support_manager.support_manager_settings` | 14 |
| `support_manager.support_manager_kb_categories` | 11 |
| `support_manager.support_manager_ai_response_analyses` | 10 |
| `support_manager.support_manager_ai_tool_analyses` | 8 |
| `support_manager.support_manager_ai_tool_uses` | 8 |

## Ticket extraction surface

All of these are on `support_manager.support_manager_tickets`.

| Need | Method | Notes |
|---|---|---|
| Tickets for one client | `getList(status, staff_id, client_id, page, order_by, get_replies, reply_types, filters)` | `client_id` is an optional int. `status` is required; `not_closed` covers every open state |
| Count for paging | `getListCount(status, staff_id, client_id, filters)` | Recorded as the pagination pair of `getList`, so `suggest_pagination_pair()` and `count_for()` work |
| One ticket | `get(ticket_id, get_replies, reply_types, staff_id)` | |
| Ticket by public code | `getTicketByCode(code, get_replies, reply_types)` | |
| Ticket history | `get_replies` and `reply_types` on `get` / `getList` | Reply types are `reply`, `note`, `log` |
| Vocabularies | `getStatuses()`, `getPriorities()`, `getReplyTypes()` | Read these rather than hard-coding the strings |
| Filters | `filters` on `getList` / `getListCount` / `getStatusCount` | Documented keys: `ticket_number`, `priority`, `department_id`, `summary`, `assigned_staff`, `last_reply` |
| Counts by status | `getStatusCount(status, staff_id, client_id, filters)` | |
| Search | `search(query, staff_id, page, order_by)`, `searchByCode(...)`, `getSearchCount(...)` | |
| Attachments | `getAttachments(...)`, `getAttachment(...)` | |

`support_manager_departments` resolves a `department_id`; `support_manager_staff`
resolves `assigned_staff`.

```python
from blesta_sdk import BlestaDiscovery

disco = BlestaDiscovery()
disco.resolve_http_method("support_manager.support_manager_tickets", "getList")  # "GET"

tickets = api.get_all(
    "support_manager.support_manager_tickets",
    "getList",
    {"status": "not_closed", "client_id": 42},
)
```

## Gaps

Recorded, not guessed: no schema method was invented to fill them.
`TestSupportManagerCoverage.test_documented_gaps_still_hold` in
`tests/test_plugin_schema.py` asserts each absence, so it goes red if a future
release documents one of them, and this page needs updating with it.

1. **No read filter on service.** Ticket/service linkage is writable: `add()`
   and `edit()` document a `service_id` var, and `validateClientService(service_id,
   client_id)` enforces it. But `service_id` is not among the documented `filters`
   keys, and no API-category method takes a `service_id` parameter. To get tickets
   per service, fetch by `client_id` and group on the ticket rows.
2. **The ticket object's fields are not documented.** `get()` returns `mixed`
   ("An stdClass object representing the ticket") and `getList()` returns `array`
   with no field list. Whether a row carries `service_id`, `date_added`,
   `date_closed` or `last_reply_date` is not stated. `order_by` defaulting to
   `['last_reply_date' => 'desc']` suggests `last_reply_date` exists, but that is
   inference. Confirm the field set against a live install. The same applies to
   replies.
3. **`reply_types` sub-fields parse as one malformed entry.** The documented
   values are on a single docblock line, so the schema records one field named
   `"reply",`. Use `getReplyTypes()` instead of that `fields` list.
4. **Custom fields are opaque.** `add()` / `edit()` take `custom_fields` keyed by
   field id; the ids are per installation and are not in the schema.
5. **`staff_id` scoping is not fully documented.** Several methods take an
   optional `staff_id` that narrows results to that staff member's departments.
   Pass the same `staff_id` to a list and its count, or they can disagree.
6. **`category` is inferred.** Methods classed `internal` (the `validate*`
   family) are still public PHP methods and so still callable through the API.
   The label is this SDK's prefix heuristic, not an upstream guarantee.
