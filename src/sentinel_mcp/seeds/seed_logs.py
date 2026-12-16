from sqlalchemy import select

from sentinel_mcp.database import SessionLocal
from sentinel_mcp.models import ErrorLog


ERROR_LOGS = [
    {
        "service_name": "orders-api",
        "endpoint": "POST /api/orders",
        "status_code": 503,
        "error_message": "Redis connection timed out while reserving inventory",
        "stack_trace": "TimeoutError: Redis command timed out\n  at app/cache/redis_client.py:84 in execute\n  at app/services/inventory.py:51 in reserve",
        "resolved": False,
        "resolution_note": "Investigating connection-pool saturation and Redis latency.",
    },
    {
        "service_name": "orders-api",
        "endpoint": "GET /api/orders/{order_id}",
        "status_code": 500,
        "error_message": "PostgreSQL connection pool exhausted",
        "stack_trace": "sqlalchemy.exc.TimeoutError: QueuePool limit reached\n  at sqlalchemy/pool/impl.py:175 in _do_get\n  at app/repositories/orders.py:37 in get_by_id",
        "resolved": False,
        "resolution_note": "Reviewing session cleanup and transaction duration.",
    },
    {
        "service_name": "orders-api",
        "endpoint": "POST /api/orders/{order_id}/confirm",
        "status_code": 422,
        "error_message": "Request validation failed: items[0].quantity must be an integer",
        "stack_trace": "pydantic_core.ValidationError: items.0.quantity\n  at app/api/orders.py:102 in confirm_order\n  at app/schemas/orders.py:28 in OrderItem",
        "resolved": True,
        "resolution_note": "Client payload was corrected to send quantity as an integer.",
    },
    {
        "service_name": "auth-api",
        "endpoint": "GET /api/profile",
        "status_code": 401,
        "error_message": "JWT token expired",
        "stack_trace": "jwt.exceptions.ExpiredSignatureError: Signature has expired\n  at app/security/tokens.py:66 in decode_access_token\n  at app/middleware/auth.py:41 in authenticate",
        "resolved": False,
        "resolution_note": "Checking refresh-token flow and access-token lifetime configuration.",
    },
    {
        "service_name": "auth-api",
        "endpoint": "POST /api/auth/refresh",
        "status_code": 401,
        "error_message": "JWT verification failed: signing key ID is not recognized",
        "stack_trace": "jwt.exceptions.InvalidKeyError: unknown key ID\n  at app/security/keys.py:53 in resolve_signing_key\n  at app/security/tokens.py:71 in decode_access_token",
        "resolved": False,
        "resolution_note": "Comparing verifier key-cache contents with the active key set.",
    },
    {
        "service_name": "billing-api",
        "endpoint": "POST /api/payments",
        "status_code": 504,
        "error_message": "Payment provider request timed out after 10 seconds",
        "stack_trace": "httpx.ReadTimeout: timed out\n  at httpx/_transports/default.py:260 in handle_request\n  at app/providers/payments.py:118 in create_payment",
        "resolved": False,
        "resolution_note": "Monitoring provider latency and reviewing timeout and retry settings.",
    },
    {
        "service_name": "billing-api",
        "endpoint": "POST /api/invoices/{invoice_id}/charge",
        "status_code": 429,
        "error_message": "Payment provider rate limit exceeded",
        "stack_trace": "app.providers.errors.RateLimitError: HTTP 429\n  at app/providers/payments.py:141 in create_payment\n  at app/services/billing.py:89 in charge_invoice",
        "resolved": False,
        "resolution_note": "Adding Retry-After handling and reducing duplicate provider requests.",
    },
    {
        "service_name": "orders-api",
        "endpoint": "PATCH /api/orders/{order_id}",
        "status_code": 422,
        "error_message": "Request validation failed: shipping_address.postal_code is required",
        "stack_trace": "pydantic_core.ValidationError: shipping_address.postal_code\n  at app/api/orders.py:76 in update_order\n  at app/schemas/orders.py:54 in OrderUpdate",
        "resolved": True,
        "resolution_note": "Updated the client schema and added a required-field contract test.",
    },
    {
        "service_name": "billing-api",
        "endpoint": "GET /api/invoices/{invoice_id}",
        "status_code": 500,
        "error_message": "Database transaction aborted after serialization failure",
        "stack_trace": "psycopg2.errors.SerializationFailure: could not serialize access\n  at app/repositories/invoices.py:112 in load_invoice\n  at app/api/invoices.py:49 in get_invoice",
        "resolved": False,
        "resolution_note": "Reviewing transaction isolation and whether this read path needs a retry.",
    },
]


def seed_logs() -> int:
    added = 0
    with SessionLocal() as session:
        for log in ERROR_LOGS:
            existing_id = session.scalar(
                select(ErrorLog.id).where(
                    ErrorLog.service_name == log["service_name"],
                    ErrorLog.endpoint == log["endpoint"],
                    ErrorLog.error_message == log["error_message"],
                )
            )
            if existing_id is not None:
                continue

            session.add(ErrorLog(**log))
            added += 1

        session.commit()

    return added


if __name__ == "__main__":
    print(f"Added {seed_logs()} error logs.")
