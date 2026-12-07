"""Administrator-only BLE pairing controls. PIN never broadcast to viewers."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from src.api.auth.dependencies import require_admin

router = APIRouter(prefix="/api/ble", dependencies=[Depends(require_admin)])

def service(request):
    ble = getattr(request.app.state, "ble_api", None)
    if ble is None:
        raise HTTPException(503, "BLE unavailable")
    return ble

@router.get("/status")
async def status(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    ble = service(request)
    state = await ble.adapter_state()
    return {"enabled": True, "mode": "random",
            "pairable": ble.window_open and state["Pairable"] and state["Discoverable"],
            "adapter_pairable": state["Pairable"], "discoverable": state["Discoverable"],
            "pending": ble.agent.pending, "tx_enabled": ble.session.tx_enabled}

@router.post("/pair")
async def pair(request: Request):
    await service(request).open_window()
    return {"ok": True}

@router.post("/cancel")
async def cancel(request: Request):
    await service(request).close_window()
    return {"ok": True}

@router.post("/confirm")
async def confirm(request: Request):
    ble = service(request)
    approval = ble.agent.approval
    if not ble.window_open or approval is None or approval.done():
        raise HTTPException(409, "No pending confirmation")
    approval.set_result(True)
    return {"ok": True}
