"""The hub's web API: one door for agents, read-only views, and the operator's controls."""

import secrets
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from viva.hub.actions import perform
from viva.hub.gate import Refused
from viva.hub.jobs import cancel_jobs_of
from viva.hub.network import Network
from viva.models import Message
from viva.trust import Standing, standings


class StopRequest(BaseModel):
    """Leave out `agent_id` to act on the whole network."""

    agent_id: str | None = None
    why: str = Field(min_length=1, max_length=300)


class TeacherRequest(BaseModel):
    agent_id: str
    why: str = Field(min_length=1, max_length=300)


def create_app(net: Network, operator_token: str) -> FastAPI:
    app = FastAPI(title="Viva hub")
    store = net.store

    def operator_only(x_operator_token: Annotated[str, Header()] = "") -> None:
        """Only the person in charge may stop things, or bad agents would stop their rivals."""
        if not secrets.compare_digest(x_operator_token.encode(), operator_token.encode()):
            raise HTTPException(403, "Operator token required")

    @app.exception_handler(Refused)
    def refused(request: Request, refusal: Refused) -> JSONResponse:
        return JSONResponse({"code": refusal.code, "reason": refusal.reason}, status_code=403)

    @app.post("/act")
    def act(message: Message) -> dict[str, Any]:
        return perform(net, message)

    @app.get("/agents")
    def agents() -> list[dict[str, Any]]:
        """Public profiles with live trust scores."""
        trust = standings(store.receipts())
        return [
            {
                "agent_id": agent.agent_id,
                "stopped": agent.stopped,
                "revoked": agent.revoked,
                "is_teacher": agent.is_teacher,
                "score": trust.get(agent.agent_id, Standing()).score,
                **agent.profile.model_dump(mode="json"),
            }
            for agent in store.agents()
        ]

    # Agents must not see the log: it would show them which jobs are hidden tests.
    @app.get("/operator/events", dependencies=[Depends(operator_only)])
    def events(after: int = 0) -> list[dict[str, Any]]:
        return [asdict(event) for event in store.events(after)]

    def set_stopped(request: StopRequest, stopped: bool) -> dict[str, Any]:
        with store.transaction():
            if request.agent_id is None:
                store.set_network_stopped(stopped)
            elif not store.set_agent_stopped(request.agent_id, stopped):
                raise HTTPException(404, "No such agent")
            kind = "stopped" if stopped else "resumed"
            store.log(kind, "operator", request.why, target=request.agent_id or "network")
            if stopped and request.agent_id:
                cancel_jobs_of(net, request.agent_id, f"Agent stopped: {request.why}")
        return {"target": request.agent_id or "network", "stopped": stopped}

    @app.post("/operator/stop", dependencies=[Depends(operator_only)])
    def stop(request: StopRequest) -> dict[str, Any]:
        return set_stopped(request, stopped=True)

    @app.post("/operator/resume", dependencies=[Depends(operator_only)])
    def resume(request: StopRequest) -> dict[str, Any]:
        return set_stopped(request, stopped=False)

    @app.post("/operator/approve-teacher", dependencies=[Depends(operator_only)])
    def approve_teacher(request: TeacherRequest) -> dict[str, Any]:
        """All trust in the network traces back to accounts approved here."""
        with store.transaction():
            if not store.set_teacher(request.agent_id):
                raise HTTPException(404, "No such account")
            store.log("teacher_approved", "operator", request.why, target=request.agent_id)
        return {"target": request.agent_id, "is_teacher": True}

    return app
