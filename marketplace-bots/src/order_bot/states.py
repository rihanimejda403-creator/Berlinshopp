"""Order state machine. Status changes only go through db.repo.transition(),
which calls can_transition() and logs every change to order_events."""

DRAFT = "draft"
SUBMITTED = "submitted"
OFFERED = "offered"
ACCEPTED = "accepted"
SPOT_PHOTO_REQUESTED = "spot_photo_requested"
PHOTO_RECEIVED = "photo_received"
ON_THE_WAY = "on_the_way"
ARRIVED = "arrived"
DELIVERED = "delivered"
CANCELLED = "cancelled"
EXPIRED = "expired"
FAILED = "failed"

TERMINAL = frozenset({DELIVERED, CANCELLED, EXPIRED, FAILED})
ENDINGS = frozenset({CANCELLED, EXPIRED, FAILED})  # reachable from any non-terminal state

# States where customer and driver are matched and the relay chat is open.
RELAY = frozenset({ACCEPTED, SPOT_PHOTO_REQUESTED, PHOTO_RECEIVED, ON_THE_WAY, ARRIVED})

# Who may cancel when.
CUSTOMER_CANCEL = frozenset({DRAFT, SUBMITTED, OFFERED, ACCEPTED, SPOT_PHOTO_REQUESTED, PHOTO_RECEIVED, ON_THE_WAY})
DRIVER_CANCEL = RELAY

FORWARD = frozenset(
    {
        (DRAFT, SUBMITTED),
        (SUBMITTED, OFFERED),
        (OFFERED, OFFERED),  # re-offered to the backup driver
        (OFFERED, ACCEPTED),
        (ACCEPTED, SPOT_PHOTO_REQUESTED),
        (SPOT_PHOTO_REQUESTED, PHOTO_RECEIVED),
        (SPOT_PHOTO_REQUESTED, ON_THE_WAY),  # driver may go before the photo arrives
        (PHOTO_RECEIVED, ON_THE_WAY),
        (ON_THE_WAY, ARRIVED),
        (ARRIVED, DELIVERED),
    }
)

ALL = frozenset(
    {DRAFT, SUBMITTED, OFFERED, ACCEPTED, SPOT_PHOTO_REQUESTED, PHOTO_RECEIVED, ON_THE_WAY, ARRIVED}
) | TERMINAL


def can_transition(current: str, new: str) -> bool:
    if current in TERMINAL or current not in ALL or new not in ALL:
        return False
    if new in ENDINGS:
        return True
    return (current, new) in FORWARD
