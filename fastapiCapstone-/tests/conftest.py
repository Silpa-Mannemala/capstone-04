import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import database
from app.db import models as _models


@pytest.fixture
def database_engine(tmp_path, monkeypatch):
	engine = create_engine(
		f"sqlite:///{tmp_path / 'test.db'}",
		connect_args={"check_same_thread": False},
	)
	database.Base.metadata.create_all(bind=engine)
	monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine))
	try:
		yield engine
	finally:
		engine.dispose()