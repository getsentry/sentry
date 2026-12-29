# Core Primitives

Base classes and decorators for billing services. No application-specific code.

## @service_method Decorator

Provides automatic observability for service methods:

**Metrics emitted:**

- `billing.service.method.called` - Method invocations
- `billing.service.method.success` - Successful completions
- `billing.service.method.error` - Failures (tagged with error_type)
- `billing.service.method.duration` - Timing (success and error)

All metrics include `service` and `method` tags.

**Validation:**

- Input must be a protobuf Message
- Output must be a protobuf Message

**Logging:**

Structured logs at start, success, and error with service name, method name, and duration.

## Example

```python
from sentry.billing.platform.core import BillingService, service_method
from sentry_protos.billing.v1.services.contract import GetContractRequest, GetContractResponse


class ContractService(BillingService):
    @service_method
    def get_contract(self, request: GetContractRequest) -> GetContractResponse:
        return GetContractResponse(contract_id=f"contract_{request.organization_id}")
```

All services are stateless with uniform construction (no `__init__` arguments).

## Cached queries with DataService

Only `DataService` subclasses support `@service_method(cacheable=True)`.
Mark a read-only query as cacheable when the protobuf
request contains everything that determines the result, including tenant and
permission scope. The decorator adds `from_cache(request)` to that method.
Direct calls always run the query without reading or updating Django's cache.

```python
from datetime import timedelta

from sentry.billing.platform.core import DataService, service_method


class ContractService(DataService):
    cache_ttl = timedelta(minutes=5)  # Defaults to one minute.

    @service_method(cacheable=True)
    def get_contract(self, request: GetContractRequest) -> GetContractResponse:
        return load_contract(request)

    @service_method
    def update_contract(self, request: UpdateContractRequest) -> UpdateContractResponse:
        return save_contract(request)


service = ContractService()
contract = service.get_contract(request)  # Always queries.
cached_contract = service.get_contract.from_cache(request)  # Queries on a miss.
service.update_contract(update_request)  # No from_cache method.
```

On a cache miss, `from_cache` runs the method and shares successful responses across instances.
The key includes the concrete service, method, request type, and serialized
request. Entries expire after `cache_ttl`. Model writes don't invalidate them
automatically. Inside an atomic block, queries skip cache reads and writes
so uncommitted results stay private.
