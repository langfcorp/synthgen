"""
The HTTP half of the World builder page: /services/synthgen/setup/*.
"""

import json
import os
import sys
import traceback
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))

from splunk.persistconn.application import PersistentServerConnectionApplication
import splunk.rest

from synthgen import setup_api, activity_api
from synthgen.log import log
from synthgen.runner import _apps_root

WRITABLE = ("synthgen", "transforms")


def _endpoint(app, conf_name, stanza=None):
    path = f"/servicesNS/nobody/{app}/configs/conf-{conf_name}"
    if stanza is not None:
        path += "/" + urllib.parse.quote(stanza, safe="")
    return path


def _write_stanza(session_key, app, conf_name, stanza, keys):
    args = [("name", stanza)] + [(k, v) for k, v in keys.items()]
    response, content = splunk.rest.simpleRequest(
        _endpoint(app, conf_name),
        sessionKey=session_key,
        method="POST",
        postargs=dict(args),
        raiseAllErrors=False,
    )
    if int(response.status) not in (409, 400):
        return int(response.status), content

    response, content = splunk.rest.simpleRequest(
        _endpoint(app, conf_name, stanza),
        sessionKey=session_key,
        method="POST",
        postargs=dict(keys),
        raiseAllErrors=False,
    )
    return int(response.status), content


def _share_globally(session_key, app, conf_name, stanza):
    response, content = splunk.rest.simpleRequest(
        _endpoint(app, conf_name, stanza) + "/acl",
        sessionKey=session_key,
        method="POST",
        raiseAllErrors=False,
        postargs={"owner": "nobody", "sharing": "global", "perms.read": "*"},
    )
    return int(response.status) in (200, 201), content


def _ensure_app(session_key, app):
    try:
        response, _ = splunk.rest.simpleRequest(
            "/servicesNS/nobody/system/apps/local/" + urllib.parse.quote(app, safe=""),
            sessionKey=session_key,
            method="GET",
            raiseAllErrors=False,
        )
        if int(response.status) == 200:
            return True, "exists"
    except splunk.ResourceNotFound:
        pass

    response, content = splunk.rest.simpleRequest(
        "/servicesNS/nobody/system/apps/local",
        sessionKey=session_key,
        method="POST",
        raiseAllErrors=False,
        postargs={"name": app, "template": "barebones", "visible": "0"},
    )
    if int(response.status) in (200, 201):
        return True, "created"
    return False, _detail(content)


def _reload(session_key, app, conf_name):
    try:
        response, _ = splunk.rest.simpleRequest(
            _endpoint(app, conf_name) + "/_reload",
            sessionKey=session_key,
            method="GET",
            raiseAllErrors=False,
        )
        return int(response.status) == 200
    except Exception:
        return False


class SetupHandler(PersistentServerConnectionApplication):
    def __init__(self, command_line=None, command_arg=None):
        super().__init__()

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------

    def handle(self, in_string):
        try:
            request = json.loads(in_string)
        except ValueError:
            return _reply(400, {"errors": ["request was not JSON"]})

        method = (request.get("method") or "GET").upper()
        op = (request.get("path_info") or "").strip("/").split("/")[0]
        session_key = (request.get("session") or {}).get("authtoken")
        apps_root = _apps_root()

        try:
            if method == "GET" and op == "worlds":
                return _reply(
                    200,
                    {
                        "worlds": setup_api.describe_worlds(apps_root),
                        "defaults": setup_api.defaults(),
                    },
                )
            if method == "GET" and op == "lookups":
                return _reply(200, {"lookups": setup_api.list_lookups(apps_root)})
            if method == "GET" and op == "apps":
                return _reply(200, {"apps": setup_api.list_apps(apps_root)})
            if method == "GET" and op == "samples":
                return _reply(200, {"samples": activity_api.list_samples(apps_root)})
            if method == "GET" and op == "sample":
                q = _query(request)
                return _reply(
                    200,
                    activity_api.read_sample(apps_root, q.get("app"), q.get("file")),
                )
            if method == "GET" and op == "behaviours":
                return _reply(200, {"behaviours": activity_api.describe_behaviours(apps_root)})
            if method == "GET" and op == "catalogue":
                q = _query(request)
                return _reply(
                    200,
                    activity_api.describe_catalogue(apps_root, world=q.get("world")),
                )
            if method == "GET" and op == "world_tables":
                q = _query(request)
                return _reply(200, activity_api.world_tables(apps_root, q.get("world")))

            if method == "POST":
                draft = _body(request)
                if op == "validate":
                    return _reply(200, setup_api.validate(apps_root, draft))
                if op == "generate_inventory":
                    app = setup_api.target_app(apps_root, draft)
                    if app != setup_api.DEFAULT_APP:
                        ok, detail = _ensure_app(session_key, app)
                        if not ok:
                            return _reply(
                                500,
                                {"errors": [f"could not create or reach app {app}: {detail}"]},
                            )
                        if detail == "created":
                            bootstrap = setup_api.app_bootstrap(
                                app, setup_api._clean(draft.get("world"))
                            )
                            for stanza, keys in bootstrap.items():
                                _write_stanza(session_key, app, "app", stanza, keys)
                    return _reply(200, setup_api.generate_inventory(apps_root, draft))
                if op == "world":
                    return self._save(apps_root, session_key, draft)
                if op == "sample":
                    return self._save_sample(apps_root, session_key, draft)
                if op == "split_preview":
                    return _reply(200, activity_api.split_preview(apps_root, draft))
                if op == "validate_activity":
                    return _reply(200, activity_api.validate_activity(apps_root, draft))
                if op == "preview_activity":
                    return _reply(200, activity_api.preview_activity(apps_root, draft))
                if op == "activity":
                    return self._save_activity(apps_root, session_key, draft)

            return _reply(
                404,
                {
                    "errors": [
                        "no such operation: {} {}. Known: GET worlds, GET lookups, "
                        "GET apps, GET samples, GET sample, GET behaviours, "
                        "GET catalogue, GET world_tables, POST validate, "
                        "POST generate_inventory, POST world, POST sample, "
                        "POST split_preview, POST validate_activity, "
                        "POST preview_activity, POST activity".format(method, op or "(none)")
                    ]
                },
            )
        except activity_api.Conflict as exc:
            payload = {"errors": [str(exc)]}
            payload.update(exc.payload)
            return _reply(409, payload)
        except ValueError as exc:
            return _reply(400, {"errors": [str(exc)]})
        except Exception as exc:
            # The traceback goes to splunkd.log, not the reply: it names
            # paths and code a caller has no need to see.
            log(
                "ERROR",
                f"synthgen setup {method} {op or '(none)'} failed: {traceback.format_exc()}",
            )
            return _reply(500, {"errors": [f"{type(exc).__name__}: {exc}"]})

    # ------------------------------------------------------------------
    # Writing config
    # ------------------------------------------------------------------

    def _write_plan(self, session_key, plan, world_id):
        app = plan["app"]

        created = False
        if app != setup_api.DEFAULT_APP:
            ok, detail = _ensure_app(session_key, app)
            if not ok:
                return None, _reply(
                    500,
                    {"errors": [f"could not create or reach app {app}: {detail}"]},
                )
            created = detail == "created"
            if created:
                bootstrap = setup_api.app_bootstrap(app, world_id)
                for stanza, keys in bootstrap.items():
                    _write_stanza(session_key, app, "app", stanza, keys)

        written = []
        unshared = []
        for conf_name, stanzas in plan["conf"].items():
            if conf_name not in WRITABLE:
                return None, _reply(
                    500,
                    {"errors": [f"refusing to write {conf_name}: not in the allowlist"]},
                )
            for stanza, keys in stanzas.items():
                status, content = _write_stanza(session_key, app, conf_name, stanza, keys)
                if status not in (200, 201):
                    return None, _reply(
                        status if status >= 400 else 500,
                        {
                            "errors": [
                                f"writing [{stanza}] to {conf_name}.conf in {app} failed "
                                f"(HTTP {status}): {_detail(content)}"
                            ],
                            "written": written,
                        },
                    )
                written.append(f"{app}: {conf_name}.conf [{stanza}]")

                if app != setup_api.DEFAULT_APP:
                    shared, _why = _share_globally(session_key, app, conf_name, stanza)
                    if not shared:
                        unshared.append(f"{conf_name}.conf [{stanza}]")

        reloaded = [name for name in plan["conf"] if _reload(session_key, app, name)]
        plan["written"] = written
        plan["reloaded"] = reloaded
        plan["app_created"] = created
        if unshared:
            plan.setdefault("warnings", []).append(
                "written, but not exported to system scope: {}. It will "
                "still take effect, because the engine reads conf off disk "
                "-- but the dashboards read it through REST from "
                "TA-synthgen's namespace and will not show it until "
                "{}/metadata carries `export = system`.".format(", ".join(unshared), app)
            )
        return plan, None

    def _save(self, apps_root, session_key, draft):
        plan = setup_api.plan_write(apps_root, draft)
        if plan["errors"]:
            return _reply(400, plan)
        result, error_reply = self._write_plan(session_key, plan, plan["world"])
        if error_reply is not None:
            return error_reply
        return _reply(200, result)

    def _save_activity(self, apps_root, session_key, draft):
        plan = activity_api.plan_activity_write(apps_root, draft)
        if plan["errors"]:
            return _reply(400, plan)
        result, error_reply = self._write_plan(session_key, plan, plan["world"])
        if error_reply is not None:
            return error_reply
        return _reply(200, result)

    def _save_sample(self, apps_root, session_key, draft):
        app = setup_api.target_app(apps_root, draft)
        if app != setup_api.DEFAULT_APP:
            ok, detail = _ensure_app(session_key, app)
            if not ok:
                return _reply(
                    500,
                    {"errors": [f"could not create or reach app {app}: {detail}"]},
                )
            if detail == "created":
                bootstrap = setup_api.app_bootstrap(
                    app, setup_api._clean(draft.get("world")) or app
                )
                for stanza, keys in bootstrap.items():
                    _write_stanza(session_key, app, "app", stanza, keys)
        return _reply(200, activity_api.save_sample(apps_root, draft))


def _query(request):
    return dict(request.get("query") or [])


def _body(request):
    raw = request.get("payload")
    if raw in (None, ""):
        raise ValueError("POST body was empty -- expected a JSON draft")
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        raise ValueError("POST body was not JSON")


def _detail(content):
    """One readable line out of whatever splunkd returned with an error."""
    if isinstance(content, bytes):
        content = content.decode("utf-8", "replace")
    text = " ".join(str(content or "").split())
    return text[:400]


def _reply(status, payload):
    return {"status": status, "payload": payload}
