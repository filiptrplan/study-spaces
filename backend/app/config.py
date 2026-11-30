from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://hackathon:hackathon@127.0.0.1:5432/hackathon"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    session_length_minutes: int = Field(default=120, gt=0)
    check_in_window_minutes: int = Field(default=15, gt=0)
    private_priority_window_minutes: int = Field(default=20, gt=0)
    public_reservation_window_minutes: int = Field(default=10, gt=0)
    break_budget_minutes: int = Field(default=30, gt=0)
    auth_mode: Literal["proxy", "demo", "guest"] = "proxy"
    # Guest mode: every browser gets its own anonymous account, kept in this cookie.
    guest_cookie_name: str = "guest_token"
    guest_cookie_secure: bool = True
    # Guest mode: anyone may open the admin pages and switch to any user id on Profile
    # (the demo_cookie_name cookie). For trying the app out with several people.
    guest_demo_tools: bool = True
    # Proxy mode: the headers the authenticating reverse proxy sets.
    user_id_header: str = "X-User-Id"
    user_name_header: str = "X-User-Name"
    admin_user_ids: list[UUID] = Field(default_factory=list)
    # Same as admin_user_ids, by the email the proxy sends in user_id_header.
    admin_emails: list[str] = Field(default_factory=list)
    dummy_user_id: UUID = UUID("00000000-0000-0000-0000-000000000001")
    # Demo mode: let a client pick its user (X-Demo-User-Id header or the cookie below).
    dummy_auth_allow_header: bool = True
    # The user id chosen on Profile (demo mode, and guest mode with guest_demo_tools).
    demo_cookie_name: str = "demo_user_id"
    # Demo mode: everyone may open the admin pages.
    dummy_is_admin: bool = True
    dummy_admin_allow_header: bool = True
    social_enabled: bool = False
    # Campus map: fetched ETH bookings and campus datasets are cached here.
    map_cache_dir: Path = BACKEND_DIR / ".cache" / "campus-map"
    # Floor plans written by scraper/extract_floors.py (served under /api/v1/map/floors).
    map_floors_dir: Path = BACKEND_DIR.parent / "scraper" / "floors"

    @property
    def admin_ids(self) -> set[UUID]:
        # Imported here: app.auth imports this module.
        from app.auth import USER_NAMESPACE

        emails = (uuid5(USER_NAMESPACE, email.strip()) for email in self.admin_emails)
        return {*self.admin_user_ids, *emails}

    @model_validator(mode="after")
    def validate_reservation_windows(self) -> "Settings":
        if not (
            self.public_reservation_window_minutes
            < self.private_priority_window_minutes
            < self.session_length_minutes
        ):
            raise ValueError("Require public window < private window < session length")
        if self.check_in_window_minutes >= self.session_length_minutes:
            raise ValueError("Check-in window must be shorter than the session")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
