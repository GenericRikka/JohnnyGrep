"""Read-only public worklist. Mutations are intentionally IRC/CLI only."""
import hashlib
import json
from flask import Flask, abort, jsonify, render_template, request
from .database import DomainError

def create_app(store):
    app=Flask(__name__)

    def snapshot(sid=None):
        try: return store.snapshot(sid)
        except DomainError:
            if sid is not None: abort(404)
            return None

    def public_snapshot(data):
        if data is None:
            return None
        result={k:v for k,v in data.items() if k != "events"}
        result["revision"]=hashlib.sha256(
            json.dumps(result,sort_keys=True,ensure_ascii=False).encode()
        ).hexdigest()
        return result

    def page(sid=None):
        data=public_snapshot(snapshot(sid))
        status=request.args.get("status","all")
        if status not in {"all","available","claimed","blocked","processed"}: status="all"
        items=[i for i in data["items"] if status=="all" or i["status"]==status] if data else []
        return render_template("worklist.html",session=data,items=items,status=status,history=store.history(),archive=sid is not None)

    app.add_url_rule("/","index",page,methods=["GET"])
    app.add_url_rule("/sessions/<int:sid>","session_page",page,methods=["GET"])

    @app.get("/api/worklist")
    def api():
        sid=request.args.get("session")
        if sid is not None:
            if not sid.isascii() or not sid.isdigit() or len(sid)>10: abort(400)
            sid=int(sid)
        result=public_snapshot(snapshot(sid))
        if result is None: return jsonify(error="No sessions"),404
        return jsonify(result)

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["Content-Security-Policy"]="default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
        return response

    return app

def wsgi_app():
    from .cli import load_config
    from .database import Store
    import os
    config=load_config(os.environ.get("BUGBUSTING_CONFIG","config.toml"),required=True)
    return create_app(Store(config["database"]))
