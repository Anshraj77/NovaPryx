from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, StringConstraints

from novapryx.models import Role


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    email: Annotated[EmailStr, Field(max_length=254)]
    password: Annotated[SecretStr, Field(min_length=1, max_length=256)]


class AcceptInvitation(Input):
    token: Annotated[SecretStr, Field(min_length=43, max_length=43)]
    password: Annotated[SecretStr, Field(min_length=1, max_length=256)]


class CreateWorkspace(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class UpdateRole(Input):
    role: Role


class CreateInvitation(UpdateRole):
    email: Annotated[EmailStr, Field(max_length=254)]


class IssuedInvitation(BaseModel):
    token: str
    expires_at: datetime


class WorkspaceAccess(BaseModel):
    id: UUID
    name: str
    role: Role


class Member(BaseModel):
    id: UUID
    email: str
    role: Role


class SessionView(BaseModel):
    id: UUID
    email: str
    csrf_token: str
    workspaces: list[WorkspaceAccess]
