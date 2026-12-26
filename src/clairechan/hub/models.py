""" The speech models the hub runs, fetched the first time each is used. """
# Imports
import logging
import tarfile
import urllib.request
from pathlib import Path

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
RELEASES: str = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


# Functions
def fetched(release: str, folder: Path) -> Path:
	""" The folder of a model, unpacked from the archive of its name in that release of sherpa-onnx when it is missing. """
	if folder.is_dir():
		return folder
	LOG.info("Downloading the model %s", folder)
	partial = folder.with_name(f"{folder.name}.part")
	url = f"{RELEASES}/{release}/{folder.name}.tar.bz2"
	with urllib.request.urlopen(url) as response, tarfile.open(fileobj=response, mode="r|bz2") as archive:
		archive.extractall(partial, filter="data")
	(partial / folder.name).rename(folder)
	partial.rmdir()
	return folder

