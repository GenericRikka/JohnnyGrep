import pytest
from bugbusting.database import Store
from bugbusting.web import create_app
from test_sessions import data

@pytest.fixture
def web(tmp_path):
    store=Store(tmp_path/"db")
    d=data()
    d["items"][0]["summary"]="<script>alert(1)</script>"
    sid=store.import_session(d)
    store.open(sid,"admin"); store.claim(123,"alice")
    return store,create_app(store).test_client()

def test_worklist(web):
    _,client=web
    response=client.get("/")
    assert response.status_code==200
    assert b"alice" in response.data and b"Inspect patch" in response.data and b"claimed" in response.data
    assert client.get("/api/worklist").json["stats"]["claimed"]==1

def test_html_escaping(web):
    _,client=web
    body=client.get("/").data
    assert b"<script>alert(1)</script>" not in body and b"&lt;script&gt;" in body

def test_post_rejected(web):
    _,client=web
    assert client.post("/").status_code==405
    assert client.post("/api/worklist",json={"owner":"bob"}).status_code==405

def test_archived_session(web):
    store,client=web
    sid=store.snapshot()["id"]
    store.close("admin")
    assert b"closed" in client.get(f"/sessions/{sid}").data
    assert client.get("/sessions/999").status_code==404

def test_empty(tmp_path):
    client=create_app(Store(tmp_path/"db")).test_client()
    assert client.get("/").status_code==200
    assert b"No sessions" in client.get("/").data
    assert client.get("/api/worklist").status_code==404
