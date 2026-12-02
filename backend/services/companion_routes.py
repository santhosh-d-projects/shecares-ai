"""Companion HTTP routes (Flask Blueprint, mounted at /companion/*).

Every route requires a Supabase Bearer token; identity always comes
from the token (see auth_service). A client-supplied user_id in a
body is accepted only as an explicit override that must exactly match
the token user, otherwise it is ignored.

Routes:
  POST /companion/chat                          (consent-gated)
  GET  /companion/conversations
  GET  /companion/conversations/<id>/messages
  POST /companion/conversations/new
  GET  /companion/history                       (alias: own conversations,
                                                or one conversation's
                                                messages via ?conversation_id=)
  GET  /companion/memory
  PUT  /companion/memory/<id>
  DELETE /companion/memory/<id>
  POST /companion/consent
  GET  /companion/status                        (mode + consent state)
"""
from flask import Blueprint, jsonify, request

from services import auth_service
from services import conversation_service as conv
from services import health_data_service as hds
from services import llm_service as llm
from services import memory_service as mem

companion_bp = Blueprint("companion", __name__)


def _auth():
    """Returns (user_id, token) or a (response, status) error tuple."""
    user_id, token, reason = auth_service.require_auth(request)
    if user_id is None:
        return None, (jsonify({
            "error": "unauthorized",
            "message": "A valid Supabase session token is required.",
            "detail": reason,
        }), 401)
    return (user_id, token), None


def _reject_mismatched_user_id(body, user_id):
    """A supplied user_id that does not match the token user is
    ignored for identity, but we tell the caller plainly."""
    if isinstance(body, dict) and body.get("user_id") is not None \
            and str(body.get("user_id")) != str(user_id):
        return jsonify({
            "error": "user_id_mismatch",
            "message": "The user_id in the request does not match the "
                       "signed-in user; it was ignored.",
        }), 400
    return None


@companion_bp.route("/companion/status", methods=["GET"])
def status():
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    return jsonify({
        "mode": llm.mode(),
        "consented": hds.get_consent(token, user_id),
        "auth_method": auth_service.verify_token(
            auth_service.get_bearer_token(request))[1],
    })


@companion_bp.route("/companion/chat", methods=["POST"])
def chat():
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    body = request.get_json(silent=True) or {}
    mismatch = _reject_mismatched_user_id(body, user_id)
    if mismatch:
        return mismatch
    result, status_code = conv.send_message(
        token, user_id,
        body.get("message", ""),
        body.get("conversation_id"),
    )
    return jsonify(result), status_code


@companion_bp.route("/companion/conversations", methods=["GET"])
def list_conversations():
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    return jsonify(conv.list_conversations(token, user_id))


@companion_bp.route("/companion/conversations/new", methods=["POST"])
def new_conversation():
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    body = request.get_json(silent=True) or {}
    mismatch = _reject_mismatched_user_id(body, user_id)
    if mismatch:
        return mismatch
    row = conv.create_conversation(token, user_id, body.get("title"))
    if row is None:
        return jsonify({"error": "could not create conversation"}), 500
    return jsonify(row), 201


@companion_bp.route("/companion/conversations/<conversation_id>/messages",
                    methods=["GET"])
def conversation_messages(conversation_id):
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    messages = conv.get_messages(token, user_id, conversation_id)
    if messages is None:
        return jsonify({"error": "conversation not found"}), 404
    return jsonify(messages)


@companion_bp.route("/companion/history", methods=["GET"])
def history():
    """Own conversation history. Without a query param: the caller's
    conversation list. With ?conversation_id=: that conversation's
    messages — 404 when it is not the caller's."""
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    conversation_id = request.args.get("conversation_id")
    if conversation_id:
        messages = conv.get_messages(token, user_id, conversation_id)
        if messages is None:
            return jsonify({"error": "conversation not found"}), 404
        return jsonify(messages)
    return jsonify(conv.list_conversations(token, user_id))


@companion_bp.route("/companion/memory", methods=["GET"])
def list_memory():
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    return jsonify(mem.list_facts(token, user_id))


@companion_bp.route("/companion/memory/<fact_id>", methods=["PUT"])
def update_memory(fact_id):
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    body = request.get_json(silent=True) or {}
    mismatch = _reject_mismatched_user_id(body, user_id)
    if mismatch:
        return mismatch
    ok = mem.update_fact(token, user_id, fact_id,
                         fact_value=body.get("fact_value"),
                         fact_key=body.get("fact_key"))
    if not ok:
        return jsonify({"error": "memory fact not found"}), 404
    return jsonify({"success": True})


@companion_bp.route("/companion/memory/<fact_id>", methods=["DELETE"])
def delete_memory(fact_id):
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    ok = mem.delete_fact(token, user_id, fact_id)
    if not ok:
        return jsonify({"error": "memory fact not found"}), 404
    return jsonify({"success": True})


@companion_bp.route("/companion/consent", methods=["POST"])
def consent():
    authed, err = _auth()
    if err:
        return err
    user_id, token = authed
    body = request.get_json(silent=True) or {}
    mismatch = _reject_mismatched_user_id(body, user_id)
    if mismatch:
        return mismatch
    if "consented" not in body:
        return jsonify({"error": "consented (true/false) is required"}), 400
    row = hds.set_consent(token, user_id, bool(body["consented"]))
    if row is None:
        return jsonify({"error": "could not save consent"}), 500
    return jsonify({"success": True, "consented": bool(row.get("consented"))})
