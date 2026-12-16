---
name: pydantic-fastapi
description: Conventions for modeling data with Pydantic v2 and serving it with FastAPI. Use when writing or reviewing Pydantic models, validators, or JSON schemas, or FastAPI routes, request and response bodies, or /docs examples.
---

# Pydantic and FastAPI

The key words MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are to be
interpreted as described in BCP 14 (RFC 2119 and RFC 8174).

These conventions apply where the project sets no rule of its own. Project
instructions take precedence.

## Types

*   Invalid states MUST NOT be representable. When the values one field may
    take depend on another, model each case as its own class and join them in
    a tagged union: `Annotated[A | B, pydantic.Field(discriminator="kind")]`.
    For example, an accepted order carries only acceptance reasons and a
    rejected one only rejection reasons.
*   A closed set of values SHOULD be an `enum.StrEnum`, not `Literal`. Use
    `Literal[Enum.MEMBER]` only for a discriminator field.
*   Annotations SHOULD NOT use `Any` or `object`. Use a concrete type, a
    union, or `pydantic.JsonValue` for arbitrary JSON.
*   Models that only carry data SHOULD be frozen.
*   Field descriptions SHOULD be attribute docstrings right below each field,
    with `use_attribute_docstrings=True`, rather than
    `Field(description=...)`. Keep `Field` for constraints and examples.
*   A validator that turns one input shape into the stored one SHOULD be a
    `BeforeValidator` with `json_schema_input_type` set, so the schema shows
    what callers send.

## API boundary

*   Request and response bodies MUST be their own models, not the domain
    models. Subclassing a domain model leaks every field added to it later
    into the public schema. Convert at the boundary with a small method, such
    as `request.to_domain()`.
*   Responses SHOULD carry only what callers act on. Keep internal details for
    the log.
*   A field that callers must send SHOULD have no default. An empty list is a
    valid value, not a reason to make the field optional.
*   Changing a public field, enum value, or shape is a breaking change. Mark
    it in the commit, for example with `BREAKING CHANGE:`.

## FastAPI

*   Routes SHOULD follow Google's resource-oriented design: standard methods
    such as `POST /v1/orders` (AIP-133) and `:batchCreate` (AIP-233), and
    custom methods such as `POST /v1/orders:verb` (AIP-136).
*   Request bodies SHOULD offer named examples for `/docs` with
    `Annotated[Model, fastapi.Body(openapi_examples={...})]`, one per
    distinct way of calling the route. Build them from one table of cases so
    related routes stay in step.
*   Map domain failures to status codes at the route: invalid input to 422,
    upstream failures to 502. A batch SHOULD return a result or an error for
    each item, in order, rather than fail as a whole.
*   Stateless services SHOULD take everything a request needs in the request,
    and load shared resources once in the app's lifespan.
*   Check the generated schema after changing models, for example that a
    tagged union renders as `oneOf` with a `discriminator`.

## Patterns

Adapt the names; the examples use an order service.

### One base model

Put the shared configuration in one base class, so every model is frozen,
rejects unknown fields, and documents its fields the same way:

```python
class FrozenDocumentedBaseModel(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(
        frozen=True,
        extra="forbid",
        use_attribute_docstrings=True,
    )
```

Change a frozen instance with `model.model_copy(update={...})`.

### Enums that document themselves

Give each member a docstring, and keep mappings from members in typed
constants rather than in `if` chains:

```python
class Size(enum.StrEnum):
    SMALL = "S"
    LARGE = "L"
    """Includes extra large."""


SIZE_CODES: Final[dict[Size, tuple[str, ...]]] = {...}
```

### Lenient input, strict storage

Accept the shapes callers send in a `BeforeValidator`, normalize them, and
store one shape. Leave an unknown value out with a warning when guessing would
be worse than not knowing; reject it when it is surely a caller error.

```python
sizes: Annotated[
    tuple[Size, ...],
    pydantic.BeforeValidator(_sizes, json_schema_input_type=list[str]),
] = ()
```

A validator that turns one item into several, such as splitting one text into
entries, belongs on the list field, not on the item.

### Request model with a conversion

```python
class CreateOrderRequest(FrozenDocumentedBaseModel):
    customer: str = pydantic.Field(min_length=1)
    items: list[RequestItem]

    def to_domain(self) -> models.Order:
        return models.Order(customer=self.customer, items=...)
```

### Tagged response

```python
class AcceptedOrder(FrozenDocumentedBaseModel):
    status: Literal[Status.ACCEPTED] = Status.ACCEPTED
    reason: AcceptReason


type OrderResponse = Annotated[
    AcceptedOrder | RejectedOrder,
    pydantic.Field(discriminator="status"),
]


def _response(result: models.Decision) -> AcceptedOrder | RejectedOrder:
    match result.reason:
        case AcceptReason():
            return AcceptedOrder(reason=result.reason)
        case RejectReason():
            return RejectedOrder(reason=result.reason)
```

Splitting the reason enum per case lets `match` pick the class, so the status
cannot disagree with its reason. FastAPI renders the alias as `oneOf` with a
discriminator mapping.

### App factory

Build the app in a function that takes its clients, so tests pass fakes and
`main` passes real ones:

```python
def create_app(client: SomeAsyncClient) -> fastapi.FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(_: fastapi.FastAPI) -> AsyncGenerator[None]:
        await concurrency.run_in_threadpool(load_data)  # blocking, once
        yield

    app = fastapi.FastAPI(title=..., lifespan=lifespan)
    ...
    return app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(message)s", stream=sys.stdout
    )
    uvicorn.run(
        create_app(SomeAsyncClient()),
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", 8000)),
    )
```

Settings come from the environment; logs go to standard output as one JSON
line per operation, with no personal data.

### Errors and batches

Translate domain errors once, in a helper the routes share, and document the
codes with `responses=`:

```python
try:
    result = await service.handle(request.to_domain(), client)
except LookupError as error:
    raise fastapi.HTTPException(422, str(error)) from error
except (UpstreamError, service.RefusedError) as error:
    raise fastapi.HTTPException(502, str(error)) from error
```

A batch gathers the items with `return_exceptions=True` and turns each
`HTTPException` into a per-item failure, re-raising anything else:

```python
outcomes = await asyncio.gather(
    *map(one, batch.requests), return_exceptions=True
)
match outcome:
    case AcceptedOrder() | RejectedOrder():
        return outcome
    case fastapi.HTTPException():
        return Failure(
            error=Error(code=outcome.status_code, message=outcome.detail)
        )
    case _:
        raise outcome
```

### Examples from one table

```python
_CASES: Final[dict[str, tuple[str, str, list[pydantic.JsonValue]]]] = {
    "single": ("One item", "alice", [{"sku": "A1", "sizes": ["S"]}]),
}
_EXAMPLES: Final[dict[str, openapi.Example]] = {
    name: {"summary": summary, "value": {"customer": customer, "items": items}}
    for name, (summary, customer, items) in _CASES.items()
}
```

Here `openapi` is `fastapi.openapi.models`. Type the table with plain types
and build the examples from it; reading values back out of `openapi.Example`
fails type checks, since its `value` may be `None`.

### Tests

*   Test the app through HTTP with `httpx.ASGITransport` and the app factory.
*   Fake an SDK client at the transport: `httpx.MockTransport` answers the
    requests the real client sends, so no network is used.
*   Assert whole response bodies where they are small; they are the
    contract.
*   Keep one test that fetches `/openapi.json`, so a schema that fails to
    build fails the suite.
*   Validate JSON Lines with `pydantic.TypeAdapter(Model).validate_json(line)`.

### Type checker friendliness

*   Spell out `None` checks. `a and a.b or ""` types as a union that includes
    `a`'s type; write `if a is None: return ""`.
*   Build a model with `model_validate` in tests when the field takes a looser
    input type than it stores, such as strings for a list of models.
