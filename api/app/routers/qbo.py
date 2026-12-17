"""QuickBooks connection routes. The callback authenticates by the signed, single-use state."""

import logging
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app import audit, crypto
from app.config import get_settings
from app.db import DbScope, scoped_session
from app.jobs.queue import enqueue
from app.models import Entity, OAuthState, QboConnection, QboRealmRegistry
from app.permissions import Action
from app.qbo import client
from app.routers.common import get_or_404
from app.services import qbo as qbo_service
from app.tenancy import TenantContext, tenant_context

log = logging.getLogger("qbo")
router = APIRouter()


def conn_out(c: QboConnection, entity_name: str = "") -> dict[str, Any]:
    return {
        "id": str(c.id),
        "entity_id": str(c.entity_id),
        "entity_name": entity_name,
        "realm_id": c.realm_id,
        "company_name": c.company_name,
        "status": c.status,
        "connected_by": c.connected_by_name or c.connected_by,
        "connected_on": c.connected_on.isoformat(),
        "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
        "last_refresh_at": c.last_refresh_at.isoformat() if c.last_refresh_at else None,
        "last_error": c.last_error,
    }


@router.get("/t/{tenant_id}/qbo/connections")
def connections(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    names = {e.id: e.legal_name for e in ctx.db.scalars(select(Entity))}
    return [
        conn_out(c, names.get(c.entity_id, ""))
        for c in ctx.db.scalars(select(QboConnection).order_by(QboConnection.connected_on))
    ]


@router.post("/t/{tenant_id}/entities/{entity_id}/qbo/connect")
def connect(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, str]:
    ctx.require(Action.MANAGE_CONNECTIONS)
    e = get_or_404(ctx, Entity, entity_id)
    nonce = secrets.token_urlsafe(24)
    ctx.db.add(
        OAuthState(nonce=nonce, tenant_id=ctx.tenant_id, entity_id=e.id, user_oid=ctx.principal.oid)
    )
    state = crypto.sign_state(
        {
            "n": nonce,
            "t": str(ctx.tenant_id),
            "e": str(e.id),
            "u": ctx.principal.oid,
            "nm": ctx.principal.name,
        }
    )
    ctx.audit("qbo.connect_start", "entity", e.id)
    return {"authorize_url": client.authorize_url(state)}


def _back(tenant_id: str | None, entity_id: str | None, result: str) -> RedirectResponse:
    # Absolute to the web app when WEB_ORIGIN is set, so the callback also works when Intuit
    # is pointed at the API host directly.
    origin = get_settings().web_origin
    if tenant_id and entity_id:
        path = f"/t/{tenant_id}/entities/{entity_id}?qbo={quote(result)}"
    else:
        path = f"/?qbo={quote(result)}"
    return RedirectResponse(origin + path, 303)


@router.get("/qbo/callback")
def callback(
    state: str = "",
    code: str = "",
    realmId: str = "",  # noqa: N803
    error: str = "",
) -> RedirectResponse:
    try:
        data = crypto.verify_state(state)
    except crypto.CryptoError:
        return _back(None, None, "invalid_state")
    tid, eid, uid, nonce = data["t"], data["e"], data["u"], data["n"]
    # Single use: claim the nonce in a firm-level transaction.
    with scoped_session(DbScope(user_oid=uid)) as db:
        st = db.get(OAuthState, nonce)
        if (
            st is None
            or st.used_at is not None
            or str(st.tenant_id) != tid
            or str(st.entity_id) != eid
            or st.user_oid != uid
        ):
            return _back(None, None, "invalid_state")
        st.used_at = datetime.now(UTC)
    if error or not code or not realmId:
        return _back(tid, eid, "cancelled")
    try:
        tokens = client.exchange_code(code)
    except client.QboError:
        return _back(tid, eid, "token_exchange_failed")

    with scoped_session(DbScope(tenant_id=tid, user_oid=uid)) as db:
        reg = db.get(QboRealmRegistry, realmId)
        if reg is not None and (str(reg.tenant_id) != tid or str(reg.entity_id) != eid):
            audit.record(
                db,
                tenant_id=uuid.UUID(tid),
                user_oid=uid,
                action="qbo.connect_blocked",
                object_type="entity",
                object_id=eid,
                after={"realm_id": realmId, "reason": "realm connected elsewhere"},
            )
            try:
                client.revoke(tokens.refresh_token)
            except client.QboError:
                log.warning("revoke after blocked connect failed")
            return _back(tid, eid, "realm_in_use")
        entity = db.get(Entity, uuid.UUID(eid))
        if entity is None:
            return _back(None, None, "invalid_state")
        try:
            company = client.QboApi(realmId, tokens.access_token).company_name()
        except client.QboError:
            company = ""
        conn = db.scalars(select(QboConnection).where(QboConnection.entity_id == entity.id)).first()
        if conn is None:
            conn = QboConnection(
                tenant_id=entity.tenant_id,
                entity_id=entity.id,
                realm_id=realmId,
                status="connected",
                connected_by=uid,
            )
            db.add(conn)
        elif conn.realm_id != realmId and conn.status != "disconnected":
            return _back(tid, eid, "different_realm_connected")
        conn.realm_id = realmId
        conn.company_name = company
        conn.status = "connected"
        conn.connected_by = uid
        conn.connected_by_name = str(data.get("nm", ""))
        conn.connected_on = datetime.now(UTC)
        conn.last_refresh_at = datetime.now(UTC)
        conn.last_error = ""
        qbo_service.store_refresh_token(conn, tokens.refresh_token)
        if reg is None:
            db.add(
                QboRealmRegistry(realm_id=realmId, tenant_id=entity.tenant_id, entity_id=entity.id)
            )
        db.flush()
        audit.record(
            db,
            tenant_id=entity.tenant_id,
            user_oid=uid,
            action="qbo.connect",
            object_type="qbo_connection",
            object_id=conn.id,
            after={"realm_id": realmId, "company_name": company},
        )
    return _back(tid, eid, "connected")


@router.post("/t/{tenant_id}/entities/{entity_id}/qbo/disconnect")
def disconnect(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.MANAGE_CONNECTIONS)
    e = get_or_404(ctx, Entity, entity_id)
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    if conn is None or conn.status == "disconnected":
        raise HTTPException(404, "Not found")
    revoked = True
    if conn.refresh_token_enc is not None:
        try:
            rt = crypto.decrypt(
                str(ctx.tenant_id), qbo_service.TOKEN_PURPOSE, conn.refresh_token_enc
            )
            client.revoke(rt)
        except (client.QboError, crypto.CryptoError, ValueError):
            revoked = False
    conn.refresh_token_enc = None
    conn.status = "disconnected"
    conn.last_error = "" if revoked else "Revoke at Intuit failed; token deleted here"
    reg = ctx.db.get(QboRealmRegistry, conn.realm_id)
    if reg is not None and reg.tenant_id == ctx.tenant_id:
        ctx.db.delete(reg)
    ctx.audit(
        "qbo.disconnect",
        "qbo_connection",
        conn.id,
        after={"realm_id": conn.realm_id, "revoked_at_intuit": revoked},
    )
    return conn_out(conn, e.legal_name)


@router.post("/t/{tenant_id}/entities/{entity_id}/qbo/refresh", status_code=202)
def refresh_now(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, str]:
    ctx.require(Action.MANAGE_CONNECTIONS)
    e = get_or_404(ctx, Entity, entity_id)
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    if conn is None or conn.status == "disconnected":
        raise HTTPException(404, "Not found")
    ctx.db.commit()
    enqueue(
        "refresh_connection",
        tenant_id=str(ctx.tenant_id),
        entity_id=str(e.id),
        actor=ctx.principal.oid,
    )
    return {"status": "queued"}
