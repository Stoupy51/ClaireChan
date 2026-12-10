""" The tool matrix as the core applies it to the sessions: the groups of her actions, the MCP servers of the user the sessions load
beside hers, and the rules that deny them what the matrix switched off. """
# Imports
import logging

from clairechan import matrix
from clairechan.app.sessions.session import DENIED
from clairechan.claude_code import mcp_servers, stream
from clairechan.link import to_core

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Classes
class Switches:
	""" What the tool matrix switches for the sessions, as far as the core knows it, kept on the Qt thread. """

	def __init__(self) -> None:
		self.groups: list[matrix.Group] = []
		""" The groups of her actions, as her face loaded them, which place the servers in the tool matrix. """
		self.group_tools: dict[str, list[str]] = {}
		""" The names of the actions of each group, by its id. """
		self.servers = mcp_servers.merged(mcp_servers.remembered(), {server: [] for server in mcp_servers.configured()})
		""" The MCP servers of the user the sessions load beside hers, with their tools, as far as they are known. """
		try:
			self.matrix = matrix.load()
		except ValueError:
			self.matrix = matrix.Matrix()
		self.deny()

	def take(self, offer: to_core.Offer) -> bool:
		""" Takes the matrix and the groups of actions her face offers, and says whether the rules changed with them. """
		self.matrix = matrix.from_json(offer.matrix)
		self.groups = [matrix.Group(group.id, group.title, group.theme, tuple(group.servers), group.vital) for group in offer.groups]
		self.group_tools = {group.id: group.tools for group in offer.groups}
		return self.deny()

	def layout(self) -> matrix.Layout:
		""" Where the groups of her actions and the servers known sit in the matrix. """
		return self.matrix.layout(self.groups, self.servers)

	def deny(self) -> bool:
		""" Sets the rules that deny the sessions the servers and tools the matrix switched off, and says whether they changed. """
		rules = self.matrix.deny_rules(self.layout(), self.servers)
		changed = rules != DENIED
		DENIED[:] = rules
		return changed

	def loaded(self, started: stream.Started) -> bool:
		""" Has the servers a session loaded join those known, remembered for the next start, logs a tool it kept against
		the rules, and says whether the servers known changed. """
		if kept := [tool for tool in started.tools if mcp_servers.denied(tool, DENIED)]:
			LOG.warning("Claude Code kept tools the tool matrix denies: %s", ", ".join(kept))
		seen = mcp_servers.tools_by_server([server for server, _status in started.servers], started.tools)
		if (known := mcp_servers.merged(self.servers, seen)) == self.servers:
			return False
		self.servers = known
		mcp_servers.remember(known)
		return True

