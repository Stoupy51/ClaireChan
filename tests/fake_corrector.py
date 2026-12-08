""" Plays Claude Haiku correcting transcripts in stream-json for the tests: it writes "Cubernetis" as "Kubernetes", answers nothing to
a transcript holding "slow" and stops at one holding "crash". """
# Imports
import json
import re
import sys


# Functions
def main() -> None:
	for line in sys.stdin:
		message = str(json.loads(line)["message"]["content"])
		transcript = re.search(r"<transcript>(.*)</transcript>", message, re.DOTALL)
		text = transcript.group(1) if transcript else ""
		if "crash" in text:
			return
		if "slow" in text:
			continue
		print(json.dumps({"type": "result", "result": text.replace("Cubernetis", "Kubernetes")}), flush=True)


if __name__ == "__main__":
	main()

