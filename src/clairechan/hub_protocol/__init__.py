""" What the hub, its runners and the PC app tell one another: the hub's settings, the connection, the events and the handoff. """
# Constants
PROTOCOL: int = 1
""" The version of the formats the hub, its runners and its clients exchange: raised only by a change an older peer cannot read,
such as a field it needs that is gone or a message it does not know. A new optional field does not raise it.
`tests/protocol_schema.json` shows every change of format, and `hub/static/js/state.js` holds the version the page speaks. """
SUBPROTOCOL: str = f"clairechan.{PROTOCOL}"
""" What a runner announces as the WebSocket subprotocol of its connection, which the hub accepts only at the same version. """

