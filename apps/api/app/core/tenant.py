from dataclasses import dataclass

from fastapi import Depends

from app.core.auth import TokenUser, UserRole, get_current_user


@dataclass(frozen=True)
class TenantContext:
    tenant_id: int
    user_id: int
    email: str
    role: UserRole


async def get_tenant_context(
    current_user: TokenUser = Depends(get_current_user),
) -> TenantContext:
    """Single dependency that binds every API query to the caller's tenant_id."""
    return TenantContext(
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
        email=current_user.email,
        role=current_user.role,
    )
