from fastapi.testclient import TestClient

from app.main import app, get_analyzer

client = TestClient(app)

BILLING_TICKET = {
    "subject": "Charged twice for my subscription",
    "description": "I was billed twice this month for the Pro plan. Please refund one charge.",
    "customer_email": "jane@example.com",
    "channel": "email",
}


class BrokenAnalyzer:
    model_id = "broken"

    async def analyze(self, ticket):
        raise RuntimeError("model unavailable")


def test_health():
    assert client.get("/healthz").json() == {"status": "ok"}


def test_ready_with_memory_store():
    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.json()["storage"] == "MemoryStore"


def test_create_ticket_returns_analysis():
    r = client.post("/tickets", json=BILLING_TICKET)
    assert r.status_code == 201
    body = r.json()
    assert body["ticket_id"].startswith("TKT-")
    assert body["category"] == "Billing"
    assert body["priority"] == "High"
    assert body["status"] == "ANALYZED"
    assert body["summary"] and body["suggested_response"]


def test_created_ticket_can_be_read_back():
    ticket_id = client.post("/tickets", json=BILLING_TICKET).json()["ticket_id"]
    r = client.get(f"/tickets/{ticket_id}")
    assert r.status_code == 200
    assert r.json()["ticket_id"] == ticket_id


def test_failed_analysis_is_saved_and_returns_502():
    app.dependency_overrides[get_analyzer] = lambda: BrokenAnalyzer()
    try:
        r = client.post("/tickets", json=BILLING_TICKET)
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 502
    ticket_id = r.json()["detail"].split()[1]
    stored = client.get(f"/tickets/{ticket_id}").json()
    assert stored["status"] == "FAILED"
    assert stored["category"] is None


def test_unknown_ticket_is_404():
    assert client.get("/tickets/TKT-NOPE").status_code == 404


def test_invalid_ticket_is_rejected():
    r = client.post("/tickets", json={"subject": "Hi", "description": "short"})
    assert r.status_code == 422


def test_root_opens_the_docs():
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/docs"
