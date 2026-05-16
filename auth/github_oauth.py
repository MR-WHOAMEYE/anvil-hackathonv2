"""
NEXUS — GitHub OAuth flow.

Real OAuth: redirects user to GitHub, exchanges code for token,
fetches user profile + repos, creates/updates user in PostgreSQL.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request, HTTPException, Depends
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from nexus.config import get_settings
from nexus.models.database import get_db, SessionLocal
from nexus.models.user import User
from nexus.models.repo import Repo
from nexus.auth.jwt_handler import create_jwt, set_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth/github", tags=["auth"])
settings = get_settings()
GITHUB_TIMEOUT = httpx.Timeout(20.0, connect=10.0)

# ── In-memory state store (Redis-backed in production) ──────
_oauth_states: dict[str, bool] = {}


@router.get("/login")
async def github_login(request: Request):
    """
    Step 1: Redirect user to GitHub's OAuth authorization page.
    Generates a cryptographic state parameter to prevent CSRF.
    """
    state = secrets.token_urlsafe(32)
    _oauth_states[state] = True

    params = {
        "client_id": settings.github_client_id,
        "redirect_uri": settings.github_callback_url,
        "scope": "repo read:user user:email",
        "state": state,
    }
    query = urlencode(params)
    return RedirectResponse(
        url=f"https://github.com/login/oauth/authorize?{query}",
        status_code=302,
    )




async def _sync_user_repos_background(user_id: int, gh_repos: list, access_token: str):
    """
    Background task to sync user repos to PostgreSQL.
    Runs async without blocking OAuth callback response.
    """
    try:
        db = SessionLocal()
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            logger.warning(f"User {user_id} not found during repo sync")
            return

        for gh_repo in gh_repos:
            if gh_repo.get("fork"):
                continue

            existing_repo = db.query(Repo).filter(Repo.github_repo_id == gh_repo["id"]).first()
            if not existing_repo:
                repo = Repo(
                    user_id=user.id,
                    github_repo_id=gh_repo["id"],
                    full_name=gh_repo["full_name"],
                    default_branch=gh_repo.get("default_branch", "main"),
                    languages=[gh_repo["language"]] if gh_repo.get("language") else [],
                    is_active=False,
                )
                db.add(repo)

        db.commit()
        logger.info(f"✓ Synced {len(gh_repos)} repos for user {user_id}")
    except Exception as e:
        logger.error(f"✗ Background repo sync failed: {e}", exc_info=True)
    finally:
        db.close()


@router.get("/callback")
async def github_callback(
    code: str,
    state: str,
    db: Session = Depends(get_db),
):
    """
    Step 2: GitHub redirects here with ?code=xxx&state=yyy.
    Exchange code → access token → fetch user → upsert DB → issue JWT.
    Repo sync happens in background to prevent timeout.
    """
    # ── Validate state (CSRF protection) ────────────────────
    if state not in _oauth_states:
        raise HTTPException(status_code=400, detail="Invalid OAuth state — possible CSRF attack")
    del _oauth_states[state]

    # ── Exchange authorization code for access token ────────
    try:
        async with httpx.AsyncClient(timeout=GITHUB_TIMEOUT) as client:
            token_resp = await client.post(
                "https://github.com/login/oauth/access_token",
                data={
                    "client_id": settings.github_client_id,
                    "client_secret": settings.github_client_secret,
                    "code": code,
                    "redirect_uri": settings.github_callback_url,
                },
                headers={"Accept": "application/json"},
            )
    except httpx.RequestError as e:
        raise HTTPException(
            status_code=504,
            detail=f"Timed out connecting to GitHub OAuth: {e.__class__.__name__}",
        ) from e

    if token_resp.status_code != 200:
        raise HTTPException(status_code=502, detail="GitHub token exchange failed")

    token_data = token_resp.json()
    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=400,
            detail=f"GitHub denied access: {token_data.get('error_description', 'unknown error')}",
        )

    # ── Fetch user profile from GitHub API ──────────────────
    try:
        async with httpx.AsyncClient(timeout=GITHUB_TIMEOUT) as client:
            headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}

            user_resp = await client.get("https://api.github.com/user", headers=headers)
            if user_resp.status_code != 200:
                raise HTTPException(status_code=502, detail="Failed to fetch GitHub user profile")
            gh_user = user_resp.json()

            # Fetch user's repos (paginated) - also in background
            repos_resp = await client.get(
                "https://api.github.com/user/repos?per_page=100&sort=updated",
                headers=headers,
            )
            gh_repos = repos_resp.json() if repos_resp.status_code == 200 else []
    except httpx.RequestError as e:
        raise HTTPException(
            status_code=504,
            detail=f"Timed out fetching GitHub account data: {e.__class__.__name__}",
        ) from e

    # ── Upsert user in PostgreSQL ───────────────────────────
    existing_user = db.query(User).filter(User.github_id == gh_user["id"]).first()

    if existing_user:
        existing_user.github_login = gh_user["login"]
        existing_user.github_token = access_token
        existing_user.avatar_url = gh_user.get("avatar_url")
        existing_user.email = gh_user.get("email")
        existing_user.last_login = datetime.now(timezone.utc)
        user = existing_user
    else:
        user = User(
            github_id=gh_user["id"],
            github_login=gh_user["login"],
            avatar_url=gh_user.get("avatar_url"),
            email=gh_user.get("email"),
        )
        user.github_token = access_token
        db.add(user)

    db.commit()
    db.refresh(user)

    # ── Create JWT and set Redis session ────────────────────
    jwt_token = create_jwt(str(user.id))
    try:
        await asyncio.wait_for(set_session(str(user.id), jwt_token), timeout=5.0)
    except asyncio.TimeoutError:
        logger.warning(f"Redis session set timeout for user {user.id}, continuing anyway")
    except Exception as e:
        logger.warning(f"Redis session set failed for user {user.id}: {e}")

    # ── Spawn background repo sync (don't wait) ────────────────
    asyncio.create_task(_sync_user_repos_background(user.id, gh_repos, access_token))

    # ── Redirect to dashboard with token ────────────────────
    return RedirectResponse(
        url=f"{settings.app_url}/dashboard?token={jwt_token}",
        status_code=302,
    )



@router.get("/logout")
async def github_logout():
    """Clear session (client should also clear stored JWT)."""
    return RedirectResponse(url="/", status_code=302)
