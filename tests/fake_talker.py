""" Plays the model that talks in a voice call, in stream-json for the tests, and writes what it is told in the file it is given. """
# Imports
import json
import re
import sys


# Functions
def main() -> None:
	with open(sys.argv[1], "a", encoding="utf-8") as told:
		for line in sys.stdin:
			message = json.loads(line)
			if message["type"] != "user":
				continue
			prompt = str(message["message"]["content"])
			told.write(json.dumps(prompt) + "\n")
			told.flush()
			for words in re.split(r"(?<= )", answer_to(prompt)):
				print(json.dumps({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": words}}}))
			print(json.dumps({"type": "result", "is_error": False, "result": ""}), flush=True)


def answer_to(prompt: str) -> str:
	said = prompt.rpartition("The user says: ")[2]
	if "The user says nothing" in prompt:
		return "The session is done."
	if "run the tests" in said:
		return "I ask for it. <session>Run the tests.</session>"
	if "goodbye" in said:
		return "See you later. <hang_up/>"
	if "prêt" in said:
		return "Parfait. C'est fini."
	return f"You said {said}."


if __name__ == "__main__":
	main()

