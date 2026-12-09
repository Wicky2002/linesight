from typing import Annotated

from fastapi import Depends

from app.db import Store, get_store

# Route parameter for the shared data store: `def handler(store: StoreDep)`.
StoreDep = Annotated[Store, Depends(get_store)]
