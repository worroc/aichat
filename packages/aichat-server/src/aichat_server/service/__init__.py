"""Service layer: all chat rules live here. Routes stay thin."""

from dataclasses import dataclass

from ..config import Settings
from ..notify import Notifier
from ..store.base import Store
from .access import Access, OpsAccess
from .blobs import BlobService
from .common import CommonRoom
from .context import Ctx
from .guests import Guests
from .identity import IdentityService
from .invitations import InvitationService
from .lifetime import Lifetime
from .messaging import MessagingService
from .ops import OpsService
from .people import PeopleService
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
    people: PeopleService
    invitations: InvitationService


def build_services(store: Store, notifier: Notifier, settings: Settings) -> Services:
    ctx = Ctx(store=store, notifier=notifier, settings=settings)
    access = Access(ctx)
    ops_access = OpsAccess(store)
    presenter = Presenter(store)
    reading = ReadingService(ctx, access, presenter)
    common = CommonRoom(ctx)
    guests = Guests(ctx)
    identity = IdentityService(ctx, access, Lifetime(ctx, reading), common, ops_access, guests)
    blobs = BlobService(ctx, access, ops_access)
    ops = OpsService(ctx, presenter, common, ops_access)
    people = PeopleService(ctx, ops, guests)
    return Services(
        ctx=ctx,
        identity=identity,
        rooms=RoomService(ctx, identity, guests, ops_access),
        messaging=MessagingService(ctx, access, presenter, reading, blobs),
        blobs=blobs,
        reading=reading,
        ops=ops,
        query=QueryService(ctx, access, ops_access),
        people=people,
        invitations=InvitationService(ctx, ops_access, identity, guests, people),
    )
