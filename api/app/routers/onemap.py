"""Auth-related endpoints for the frontend.

Today this is just `/api/onemap/token` so the frontend can fetch a
fresh JWT for tile/Themes calls without the credentials living in
the browser bundle.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/onemap", tags=["onemap"])


@router.get("/token")
async def onemap_token(request: Request) -> dict[str, str]:
    client = request.app.state.onemap
    token = await client.get_token()
    if not token:
        raise HTTPException(status_code=503, detail="OneMap token unavailable")
    return {"token": token}
