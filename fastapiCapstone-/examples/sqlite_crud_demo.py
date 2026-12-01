from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import URL, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
	pass


class SampleDevice(Base):
	__tablename__ = "devices"

	device_id: Mapped[str] = mapped_column(primary_key=True)
	status: Mapped[str]


def main() -> None:
	with TemporaryDirectory() as directory:
		database_path = Path(directory) / "crud_demo.db"
		engine = create_engine(URL.create("sqlite", database=str(database_path)))
		try:
			Base.metadata.create_all(engine)
			with Session(engine) as session:
				device = SampleDevice(device_id="DEMO-101", status="online")
				session.add(device)
				session.commit()
				print("Create: added DEMO-101 with status online.")

				device = session.get(SampleDevice, "DEMO-101")
				print(f"Read: DEMO-101 has status {device.status}.")

				device.status = "offline"
				session.commit()
				print(f"Update: changed DEMO-101 to {device.status}.")

				session.delete(device)
				session.commit()
				print(f"Delete: DEMO-101 exists: {session.get(SampleDevice, 'DEMO-101') is not None}.")
		finally:
			engine.dispose()


if __name__ == "__main__":
	main()