"""Who is signed in and what they may open (the role OpenBoxes' interceptors play)."""

from typing import Annotated

from fastapi import Depends, Request

from replenishment.container import Container
from replenishment.domain.models import Role
from replenishment.services.review_service import CurrentUser


class NotSignedInError(Exception):
    """No valid session."""


def get_container(request: Request) -> Container:
    return request.app.state.container


def current_user(request: Request) -> CurrentUser:
    user_id = request.session.get("user_id")
    known = get_container(request).stock.users().get(user_id)
    if known is None:
        raise NotSignedInError
    return CurrentUser(user_id, *known)


def _manager(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    user.require(Role.MANAGER)
    return user


def _admin(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    user.require(Role.ADMIN)
    return user


async def _form_fields(request: Request) -> dict[str, str]:
    """Raw form text; parse_review() does the real checking."""
    return {key: str(value) for key, value in (await request.form()).items()}


Services = Annotated[Container, Depends(get_container)]
Manager = Annotated[CurrentUser, Depends(_manager)]
Admin = Annotated[CurrentUser, Depends(_admin)]
FormFields = Annotated[dict[str, str], Depends(_form_fields)]
