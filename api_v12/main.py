"""V1.2 delivery API composed from the existing V1.0 service."""

from ipaddress import ip_address
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request

from api_v10 import main as legacy
from api_v12.evidence import Evidence, read_evidence


app = FastAPI(title="DBAgent API", version="1.2", lifespan=legacy.lifespan)
app.middleware("http")(legacy.add_request_id)
app.add_api_route("/health", legacy.health, methods=["GET"])
app.add_api_route("/tools", legacy.list_tools, methods=["GET"], response_model=list[legacy.ToolInfo])
app.add_api_route("/chat", legacy.chat, methods=["POST"], response_model=legacy.ChatResponse)


@app.get("/version")
def version():
    return {"version": "1.2"}


@app.get("/requests/{request_id}/evidence", response_model=Evidence)
def request_evidence(request_id: UUID, request: Request):
    try:
        local = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    if not local:
        raise HTTPException(403, "请求证据仅在本机可用。")
    try:
        evidence = read_evidence(request_id)
    except FileNotFoundError:
        evidence = None
    except OSError:
        raise HTTPException(503, "追踪暂不可读。") from None
    if evidence is None:
        raise HTTPException(404, "近期已完成的请求中未找到这条证据。")
    return evidence
