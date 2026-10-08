"""Account and System Settings routes."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.routes.auth import get_current_user
from app.core.app_settings import (
    is_update_all_expiries_enabled,
    set_update_all_expiries_enabled,
)
from app.db import models

router = APIRouter(prefix="/account", tags=["Account"])


class AccountSettingsResponse(BaseModel):
    update_all_expiries: bool


class UpdateAccountSettingsRequest(BaseModel):
    update_all_expiries: bool


@router.get("/settings", response_model=AccountSettingsResponse)
async def get_account_settings(
    user: models.User = Depends(get_current_user),
) -> AccountSettingsResponse:
    """Return the user/system account settings."""
    return AccountSettingsResponse(
        update_all_expiries=is_update_all_expiries_enabled()
    )


@router.post("/settings", response_model=AccountSettingsResponse)
@router.put("/settings", response_model=AccountSettingsResponse)
@router.patch("/settings", response_model=AccountSettingsResponse)
async def update_account_settings(
    body: UpdateAccountSettingsRequest,
    user: models.User = Depends(get_current_user),
) -> AccountSettingsResponse:
    """Update the 'Update All Expiries (Last 2 Months)' toggle setting."""
    new_val = await set_update_all_expiries_enabled(body.update_all_expiries)
    return AccountSettingsResponse(update_all_expiries=new_val)
