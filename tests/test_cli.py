import json
from bugbusting.cli import main
from bugbusting.database import Store
from test_sessions import data

def test_cli_import_export(tmp_path,capsys):
    db=tmp_path/"test.sqlite"; source=tmp_path/"session.json"
    source.write_text(json.dumps(data()))
    assert main(["--database",str(db),"import",str(source)])==0
    assert capsys.readouterr().out.strip()=="1"
    store=Store(db)
    store.open(1,"admin"); store.claim(123,"alice"); store.done(123,"alice","Reviewed")
    store.close("admin")
    assert main(["--database",str(db),"export","1"])==0
    result=json.loads(capsys.readouterr().out)
    assert result["state"]=="closed" and result["items"][0]["outcome"]=="Reviewed"
