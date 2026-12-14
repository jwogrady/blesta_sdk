# Scope: generic Blesta access, no consumer meaning

`blesta_sdk` gives any program generic access to a Blesta install. It knows
how to talk to Blesta. It does not know what any one business means by the
data it brings back. This page states that boundary as a rule and records the
audit that checks the code against it.

---

## The rule

**The SDK owns:**

- **Authentication**: Basic Auth and header auth, credentials from the
  environment.
- **Transport**: HTTP requests through `requests`, or `httpx` for the async
  client, plus the PHP CLI client.
- **Pagination**: `get_all`, `iter_all`, `call_all`, `count_for`, and the
  count-method pairing.
- **Retries**: backoff with jitter on transient failures (`max_retries`,
  off by default).
- **Parsing**: `BlestaResponse`, errors, CSV report data.
- **Wire-format coercion**: `blesta_sdk.coerce`, which handles how Blesta
  encodes values (keyed lists, numbers sent as strings, zero dates). It does
  not decide what those values mean.
- **Schema discovery**: the bundled core and plugin schemas, verb
  resolution, and capability reports.
- **The generic `blesta` CLI and `blesta-mcp` server**: Blesta's models and
  methods, exposed as Blesta names them.
- **Opt-in safety**: read-only mode, redaction, and similar guards a caller
  turns on.

**The SDK holds no consumer's business meaning.** That covers:

- what a *customer*, a *Prime* or an *active* account is to a given business;
- package taxonomies, such as which packages count as hosting and which as
  add-ons;
- joins between models, such as how a domain relates to the service behind
  it, or how a client rolls up to an owner;
- measures and policy built on any of those.

Those belong to the consumer. For example, Status26's meanings live in Blare
(`blare.taxonomy`, `blare.queries`), which depends on the SDK. The SDK never
depends on Blare.

**A consumer that needs a generic capability files an SDK issue.** If a
consumer has to work around a gap in the SDK, such as a missing helper, a
transport quirk or a schema miss, the gap gets fixed here, in generic form, for
every consumer. It is not patched in the consumer, and it does not come into
the SDK in a shape that fits only one business.

### Why

The SDK is published under AGPL-3.0 and used by more than one consumer. Any
business meaning placed in it would be one business's definition imposed on
the rest, and it would drift from the consumer's own copy, which is the copy
that counts. Keeping the dependency one-way means each meaning has exactly one
implementation, in the consumer that owns it.

This mirrors Blare's `docs/explanation/architecture.md`, "Dependency
direction", seen from the SDK side.

### Telling the two apart

Ask whether the answer would differ between two businesses running the same
Blesta install.

| Question | Same for everyone? | Where it lives |
|---|---|---|
| How is `date_closed` encoded when an invoice is open? | yes | SDK (`coerce.blesta_date`) |
| Which HTTP verb does `Clients.clearClientCache` use? | yes | SDK (schema) |
| Which `status` values does Blesta accept for `Invoices.getList`? | yes | SDK (schema) |
| Which clients count as "active"? | no | consumer |
| Is package 42 hosting? | no | consumer |
| Which client owns this domain's account? | no | consumer |

---

## Audit of `src/`

Run on 2026-12-14 against `main` at `e8893dc`. The search looked for
consumer and business vocabulary across `src/blesta_sdk/`:

```sh
grep -rniE "prime|apex|blare|status26|aware|jef|hoa|churn|mrr|retention|taxonom|vip|tier|wholesale|reseller|customer|\"active\"|hosting|join" src/ --include=*.py
```

### Findings

1. **The Prime prompt (the known case): already renamed.**
   `blesta_map_to_prime_account` was renamed to `blesta_map_to_target_system`
   in `1b2dcdb` (#130, closed). The prompt text is generic and does not use the
   word "Prime". The old name survives only as a deprecated alias, so existing
   MCP clients keep working:
   - the `blesta_map_to_prime_account` entry in `PROMPT_REGISTRY`,
     described as deprecated;
   - the module attribute `MAP_TO_PRIME_ACCOUNT_PROMPT`, which raises a
     `DeprecationWarning`.

   Both are in `src/blesta_sdk/mcp/prompts.py` and are marked for removal in
   1.0. They are a compatibility shim, not business meaning, and the rule
   allows them until then.

2. **`coerce.py` names a consumer in its docstring.** The module docstring
   says the helpers' behaviour "is pinned to the helpers in blare's
   `_util.py`". The code carries no Blare meaning: the helpers decode
   Blesta's wire format and nothing else. The sentence does, however, tie the
   SDK's contract to one consumer's file. The rule says the contract is the
   documented behaviour of each helper, which is covered by
   `tests/test_coerce.py`. Follow-up: reword the docstring to state that
   contract without naming a consumer.

3. **No other matches carry consumer meaning.**
   - "customer" appears only in the `blesta_extract_customer_snapshot` MCP
     prompt, as plain English for a Blesta client. It defines nothing; it
     lists the generic models to extract (`Clients`, `Contacts`, `Services`,
     `Invoices`).
   - `"active"` appears only in `cli/formatters.py`, as an example of a
     string the CLI does not coerce to a number.
   - "join" matches are `str.join` and `shlex.join`.
   - No matches for Apex, Status26, Aware, taxonomy, tier or reseller
     vocabulary.

Run the audit again whenever a prompt, a CLI command or a helper module is
added.
