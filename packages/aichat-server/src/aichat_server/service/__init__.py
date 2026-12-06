"""Service layer: all chat rules live here. Routes stay thin."""

from dataclasses import dataclass
from pathlib import Path

from ..config import Settings
from ..notify import Notifier
from ..operators import OperatorKeys
from ..store.base import Store
from .access import Access
from .blobs import BlobService
from .common import CommonRoom
from .context import Ctx
from .identity import IdentityService
from .lifetime import Lifetime
from .messaging import MessagingService
from .operators import OperatorService
from .ops import OpsService
from .present import Presenter
from .query import QueryService
from .reading import ReadingService
from .rooms import RoomService


@dataclass
class Services:
    ctx: Ctx
    identity: IdentityService
    rooms: RoomService
    messaging: MessagingService
    blobs: BlobService
    reading: ReadingService
    ops: OpsService
    query: QueryService
    operators: OperatorService


def build_services(store: Store, notifier: Notifier, settings: Settings) -> Services:
    ctx = Ctx(store=store, notifier=notifier, settings=settings)
    access = Access(ctx)
    presenter = Presenter(store)
    reading = ReadingService(ctx, access, presenter)
    common = CommonRoom(ctx)
    identity = IdentityService(ctx, access, Lifetime(ctx, reading), common)
    blobs = BlobService(ctx, access)
    return Services(
        ctx=ctx,
        identity=identity,
        rooms=RoomService(ctx, identity),
        messaging=MessagingService(ctx, access, presenter, reading, blobs),
        blobs=blobs,
        reading=reading,
        ops=OpsService(ctx, presenter, common),
        query=QueryService(ctx, access),
        operators=OperatorService(settings, OperatorKeys(Path(settings.operator_keys_file).expanduser())),
    )
