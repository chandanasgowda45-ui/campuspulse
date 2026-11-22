"""Initial CampusPulse schema."""

from sqlalchemy import MetaData

from database.models import metadata


def upgrade(engine):
    metadata.create_all(engine)


def downgrade(engine):
    metadata.drop_all(engine)
