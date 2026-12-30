from concurrent.futures import ThreadPoolExecutor
import pytest
from bugbusting.database import Store, DomainError

def data(title="Pilot", ids=(123,124)):
    return {"title":title,"scope":"src","items":[{"pr_id":i,"summary":f"Example {i}","component":"bin","objective":"Inspect patch","patch_status":"unchecked","prerequisites":"None","difficulty":"easy"} for i in ids]}

@pytest.fixture
def store(tmp_path):
    s=Store(tmp_path/"data.sqlite")
    s.open(s.import_session(data()),"admin")
    return s

def test_concurrent_claim(store):
    def claim(account):
        try: store.claim(123,account); return True
        except DomainError: return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(claim, ["alice","bob"]))==1
    assert store.snapshot()["items"][0]["owner"] in ("alice","bob")

def test_owner_only(store):
    store.claim(123,"Alice")
    for action in (lambda:store.release(123,"bob"),lambda:store.done(123,"bob","ok"),lambda:store.block(123,"bob","wait")):
        with pytest.raises(DomainError): action()
    store.release(123,"ALICE")
    assert store.snapshot()["items"][0]["status"]=="available"

def test_block_and_finish(store):
    store.claim(123,"alice"); store.block(123,"alice","Need VM")
    i=store.snapshot()["items"][0]
    assert (i["status"],i["owner"],i["outcome"])==("blocked","alice","Need VM")
    store.done(123,"alice","Reproduced")
    i=store.snapshot()["items"][0]
    assert (i["status"],i["owner"],i["outcome"])==("processed","alice","Reproduced")
    assert store.snapshot()["stats"]["processed"]==1

def test_close_freezes_history(store):
    first=store.snapshot()["id"]
    store.claim(123,"alice"); store.claim(124,"bob"); store.done(124,"bob","Reviewed")
    store.close("admin")
    old=store.snapshot(first)
    assert old["state"]=="closed"
    assert old["items"][0]["owner"] is None
    assert old["items"][1]["owner"]=="bob"
    second=store.import_session(data("Next"))
    store.open(second,"admin"); store.claim(123,"charlie")
    assert store.snapshot(first)==old

def test_import_atomic(store):
    before=store.history()
    with pytest.raises(DomainError): store.import_session(data(ids=(123,123)))
    assert store.history()==before

def test_restart(store):
    store.claim(123,"alice")
    assert Store(store.path).snapshot()==store.snapshot()

def test_session_and_empty_outcomes(store):
    next_id=store.import_session(data("Next"))
    with pytest.raises(DomainError): store.open(next_id,"admin")
    store.claim(123,"alice")
    with pytest.raises(DomainError): store.done(123,"alice"," ")
    store.close("admin")
    with pytest.raises(DomainError): store.claim(123,"alice")
    with pytest.raises(DomainError): store.open(1,"admin")
