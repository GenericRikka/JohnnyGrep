"""CLI for local import/export and launching the two service processes."""
import argparse
import json
import logging
from pathlib import Path
import sys
import tomllib
from urllib.parse import urlsplit
from .database import Store,DomainError,normalize_account

DEFAULT={"database":"bugbusting.sqlite","web":{"host":"127.0.0.1","port":8080,"public_url":"http://127.0.0.1:8080/"}}

def load_config(path,required=False):
    p=Path(path)
    if not p.is_file():
        if required: raise DomainError(f"Configuration not found: {p}")
        return {"database":DEFAULT["database"],"web":dict(DEFAULT["web"])}
    with p.open("rb") as f: config=tomllib.load(f)
    config.setdefault("database",DEFAULT["database"])
    config["web"]={**DEFAULT["web"],**config.get("web",{})}
    db=Path(config["database"])
    if not db.is_absolute(): config["database"]=str(p.resolve().parent/db)
    return config

def validate_irc(config):
    c=config.get("irc",{})
    for k in ("host","nick","account","channel","password_env"):
        v=c.get(k)
        if not isinstance(v,str) or not v or any(x.isspace() or ord(x)<33 or ord(x)==127 for x in v):
            raise DomainError(f"Invalid IRC setting: {k}")
    if not c["channel"].startswith("#") or "," in c["channel"]: raise DomainError("Configure one IRC channel")
    if type(c.get("port")) is not int or not 1<=c["port"]<=65535: raise DomainError("Invalid IRC port")
    if not isinstance(c.get("coordinators"),list) or not c["coordinators"]: raise DomainError("At least one coordinator is required")
    for a in c["coordinators"]: normalize_account(a)
    u=urlsplit(config["web"]["public_url"])
    if u.scheme not in ("http","https") or not u.netloc: raise DomainError("Invalid public worklist URL")

def main(argv=None):
    parser=argparse.ArgumentParser(prog="bugbusting")
    parser.add_argument("--config",default="config.toml")
    parser.add_argument("--database")
    sub=parser.add_subparsers(dest="command",required=True)
    imp=sub.add_parser("import"); imp.add_argument("file")
    exp=sub.add_parser("export"); exp.add_argument("session_id",type=int)
    sub.add_parser("list")
    schedule=sub.add_parser("schedule")
    schedule.add_argument("session_id",type=int)
    schedule.add_argument("--start",required=True)
    schedule.add_argument("--end")
    sub.add_parser("bot")
    sub.add_parser("web")
    args=parser.parse_args(argv)
    try:
        config=load_config(args.config,required=args.command=="bot")
        store=Store(args.database or config["database"])
        if args.command=="import":
            with open(args.file,encoding="utf-8") as file: print(store.import_session(json.load(file)))
        elif args.command=="export":
            print(json.dumps(store.snapshot(args.session_id),ensure_ascii=False,indent=2))
        elif args.command=="schedule":
            store.schedule(args.session_id,args.start,args.end)
            print(f"Session {args.session_id} scheduled.")
        elif args.command=="list":
            print(json.dumps(store.history(),ensure_ascii=False,indent=2))
        elif args.command=="bot":
            validate_irc(config)
            from .bot import run_bot
            logging.basicConfig(level=logging.INFO)
            run_bot(config,store)
        elif args.command=="web":
            from .web import create_app
            create_app(store).run(host=config["web"]["host"],port=config["web"]["port"],debug=False)
        return 0
    except (DomainError,OSError,json.JSONDecodeError,tomllib.TOMLDecodeError) as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
