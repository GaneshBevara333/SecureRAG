from typing import List
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.db.models import ApiKey, Chunk, Document, Feedback, QueryLog, TeamMember, User
from app.auth.jwt import hash_password
from app.auth.deps import get_current_user, require_admin, CurrentUser
from app.llm.cache import bump_corpus_version

router = APIRouter(prefix="/orgs", tags=["organizations"])


class AddMemberRequest(BaseModel):
    email: str = Field(..., min_length=3, description="Member email address")
    password: str = Field(..., min_length=6, description="Temporary password")
    role: str = Field("member", description="'admin' or 'member'")


class MemberResponse(BaseModel):
    id: str
    org_id: str
    email: str
    role: str


@router.post("/members", response_model=MemberResponse, status_code=status.HTTP_201_CREATED)
def add_member(
    payload: AddMemberRequest,
    current_admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin invites/adds a new member to the organization."""
    if payload.role not in ("admin", "member"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Role must be either 'admin' or 'member'",
        )

    existing_user = db.query(User).filter(User.email == payload.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email already exists",
        )

    user = User(
        org_id=current_admin.org_id,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return MemberResponse(
        id=user.id,
        org_id=user.org_id,
        email=user.email,
        role=user.role,
    )


@router.get("/members", response_model=List[MemberResponse])
def list_members(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all members belonging to the current user's organization."""
    members = db.query(User).filter(User.org_id == current_user.org_id).all()
    return [
        MemberResponse(
            id=m.id,
            org_id=m.org_id,
            email=m.email,
            role=m.role,
        )
        for m in members
    ]


@router.delete("/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    user_id: str,
    current_admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Admin removes a member from the organization.
    Everything the member owns is deleted with them (documents and chunks, API keys,
    team memberships, query logs and feedback).
    """
    if user_id == current_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove your own account.",
        )

    user = db.query(User).filter(User.id == user_id, User.org_id == current_admin.org_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found in your organization")

    # Delete everything the member owns explicitly (children first), so this works the same
    # whether or not the database enforces ON DELETE CASCADE.
    doc_ids = [d for (d,) in db.query(Document.id).filter(Document.owner_id == user_id).all()]
    if doc_ids:
        db.query(Chunk).filter(Chunk.document_id.in_(doc_ids)).delete(synchronize_session=False)
        db.query(Document).filter(Document.id.in_(doc_ids)).delete(synchronize_session=False)
    log_ids = [q for (q,) in db.query(QueryLog.id).filter(QueryLog.user_id == user_id).all()]
    if log_ids:
        db.query(Feedback).filter(Feedback.query_log_id.in_(log_ids)).delete(synchronize_session=False)
        db.query(QueryLog).filter(QueryLog.id.in_(log_ids)).delete(synchronize_session=False)
    db.query(ApiKey).filter(ApiKey.user_id == user_id).delete(synchronize_session=False)
    db.query(TeamMember).filter(TeamMember.user_id == user_id).delete(synchronize_session=False)
    db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
    db.commit()
    # Their documents are gone, so cached answers that used them are stale
    bump_corpus_version(db, current_admin.org_id)
