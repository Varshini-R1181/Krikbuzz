from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test.db"
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        '<html><head><meta name="csp-nonce" content="" /></head>'
        "<body>Krikbuzz Test SPA</body></html>",
        encoding="utf-8",
    )
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")

    return Settings(
        env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        jwt_secret="test-jwt-secret-key-at-least-32-bytes-long",
        jwt_expire_minutes=60,
        admin_email="admin@example.com",
        admin_password="AdminTestPassword123!",
        admin_name="Test Admin",
        frontend_dist_dir=dist_dir,
        enable_simulator=False,
    )


@pytest.fixture
async def app(test_settings: Settings):
    application = create_app(test_settings)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client
