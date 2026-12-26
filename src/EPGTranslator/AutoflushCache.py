from bisect import insort
from json import dump, load
from os import remove, replace
from os.path import exists
from time import time


class AutoflushCache:
	"""A cache whose keys are removed after a time that is set for each of them. This happens on add() or fetch() calls."""

	def __init__(self, nullReturn=None, limit=500):
		self.cache = {}
		self.timeouts = []  # Sorted (absolute timeout, key) tuples.
		self.nullReturn = nullReturn
		self.limit = limit  # The maximum number of keys.
		self.modified = False  # Not saved yet.

	def flush(self):  # Remove the items that are out of date, they are at the head of the list.
		now = time()
		while self.timeouts and self.timeouts[0][0] <= now:
			self.cache.pop(self.timeouts.pop(0)[1], None)

	# Add or replace a key with its absolute timeout.
	def add(self, key, value, timeout):
		self.flush()
		if key in self.cache:
			self.timeouts = [x for x in self.timeouts if x[1] != key]
		self.cache[key] = value
		insort(self.timeouts, (int(timeout), key))
		self.modified = True
		while len(self.timeouts) > self.limit:  # Remove those that would stay the longest, the current ones end first.
			self.cache.pop(self.timeouts.pop()[1], None)

	def fetch(self, key):  # The value of a key, or nullReturn if there is no such key.
		self.flush()
		return self.cache.get(key, self.nullReturn)

	def purge(self):
		self.cache = {}
		self.timeouts = []
		self.modified = True

	# Write all keys to a file, if something has changed since the last time. The values must be lists or tuples of simple types.
	def save(self, filename):
		if self.modified:
			self.flush()
			try:
				if self.timeouts:
					data = [(timeout, key, self.cache[key]) for timeout, key in self.timeouts]
					with open(f"{filename}.tmp", "w", encoding="utf-8") as f:
						dump(data, f, ensure_ascii=False, separators=(",", ":"))
					replace(f"{filename}.tmp", filename)
				elif exists(filename):
					remove(filename)
				self.modified = False
			except OSError as err:
				print(f"[AutoflushCache] save: {err}")

	# Read the keys from a file, those that are out of date are dropped. A missing or damaged file is an empty cache.
	def load(self, filename):
		if exists(filename):
			try:
				with open(filename, encoding="utf-8") as f:
					data = sorted((int(timeout), str(key), tuple(value)) for timeout, key, value in load(f))
			except (OSError, ValueError, TypeError) as err:
				print(f"[AutoflushCache] load: {err}")
			else:
				self.cache = {key: value for timeout, key, value in data}
				self.timeouts = [x[:2] for x in data]
				self.modified = False
				self.flush()
