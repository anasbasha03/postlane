import os

from fastapi import HTTPException, Request, status

from authentication import resolve_authenticated_company


def get_development_company_id(request: Request = None) -> int:
    """Resolve verified membership, or explicitly enabled local demo context.

    The legacy function name remains for existing dependency overrides.
    SQL/data-access functions receive only the company resolved here.
    """
    mode = os.getenv("AUTH_MODE", "authenticated")
    if mode == "authenticated":
        if request is None:
            raise HTTPException(401, "Authentication required.")
        return resolve_authenticated_company(request)
    if mode != "development" or os.getenv("APP_ENV", "").strip().lower() != "development":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authenticated company context is required.",
        )

    configured_company_id = os.getenv("DEV_COMPANY_ID")

    if not configured_company_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Development company context is not configured.",
        )

    try:
        company_id = int(configured_company_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Development company context is invalid.",
        ) from error

    if company_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Development company context is invalid.",
        )

    return company_id
