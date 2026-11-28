import pytest
from dotenv import load_dotenv

from simulator.config.settings import REPO_ROOT, Settings, load_settings
from simulator.world.catalog import load_products
from simulator.world.prices import World

# `.env` wins when present; `.env.example` fills the gaps so tests run on a fresh clone.
load_dotenv(REPO_ROOT / ".env")
load_dotenv(REPO_ROOT / ".env.example")


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings with all generated output redirected to a temporary directory."""
    return load_settings().with_(output_root=tmp_path)


@pytest.fixture(scope="session")
def products():
    return load_products()


@pytest.fixture(scope="session")
def world(products) -> World:
    return World(42, products)
