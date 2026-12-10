from alembic import context

from app.accounting import models  # noqa: F401
from app.approvals import models as approval_models  # noqa: F401
from app.auth import models as auth_models  # noqa: F401
from app.db import Base, database_url, make_engine
from app.processing import models as processing_models  # noqa: F401
from app.reimbursements import models as reimbursement_models  # noqa: F401
from app.request_updates import models as request_update_models  # noqa: F401
from app.signatures import models as signature_models  # noqa: F401

target_metadata = Base.metadata


def run_online(connection):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    supplied_connection = context.config.attributes.get("connection")
    if supplied_connection is not None:
        run_online(supplied_connection)
    else:
        with make_engine().connect() as connection:
            run_online(connection)
