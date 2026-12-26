# The translation of texts and events, with the caches. Loaded when something is translated for the first time.
from json import loads
from re import DOTALL, MULTILINE, VERBOSE, compile as reCompile
from time import monotonic, sleep, time
from traceback import print_exc
from twisted.internet import reactor
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from Components.config import config
from Tools.Directories import SCOPE_CONFIG, resolveFilename

from . import _
from .AutoflushCache import AutoflushCache


class EpgItem:
	"""The positions of the values in an event of eEPGCache.lookupEvent()."""

	OPTIONS = "BDTSEINX"  # X is a setting and returns no value.
	(BEGIN, DURATION, TITLE, SHORT, EXTENDED, ID, NAME) = range(7)
	PLAY_BEGIN = 7  # Only for recordings: the start of the playback.


class TranslationServices:
	"""The calls to the translation services, the only code that knows their addresses and answers.

	Each service returns the translated text and the language it has detected. All of this runs in a thread.
	"""

	PAUSE = 600  # A service that refuses to work is the last choice for ten minutes.
	LONG_PAUSE = 43200  # DeepL: the key is wrong (403) or the characters of the month are used up (456).
	NAMES = {"google": "Google", "googleClients": "Google", "myMemory": "MyMemory", "deepL": "DeepL"}
	DEEPL_LANGUAGES = {"en": "EN-GB", "no": "NB", "pt": "PT-PT"}
	DETECTED_LANGUAGES = {"fil": "tl", "jv": "jw", "nb": "no"}  # Other codes for languages of our list.
	DEEPL_SEPARATORS = reCompile(r"(^\*{3,}\n)", MULTILINE)
	MYMEMORY_PIECES = reCompile(r".{1,450}(?:\n|$)|.{1,449}[.!?]\s|.{1,449}\s|.{1,450}", DOTALL)

	def __init__(self):
		self.pauses = {}  # The name of a service -> the end of its pause.
		self.lastFetch = 0

	def fetchJson(self, url, params, post, headers=()):
		delay = self.lastFetch + 0.3 - monotonic()  # Leave some time between two calls.
		if delay > 0:
			sleep(delay)
		self.lastFetch = monotonic()
		query = urlencode(params, doseq=True)
		request = Request(url, data=query.encode("utf-8")) if post else Request(f"{url}?{query}")
		request.add_header("User-Agent", "Mozilla/5.0")
		for name, value in headers:
			request.add_header(name, value)
		with urlopen(request, timeout=10) as response:
			return loads(response.read().decode("utf-8"))

	# https://translate.google.com/m redirects to a captcha (HTTP 429), so use the JSON interfaces. Each of them is only
	# reliable with one method: this one is often refused (429) for GET, the second one always for POST.
	# The answer is a list of sentences and the language: [[["translated", "original", ...], ...], None, "de", ...]
	def google(self, text, source, dest):
		params = {"client": "gtx", "sl": source, "tl": dest, "dt": "t", "q": text}
		data = self.fetchJson("https://translate.googleapis.com/translate_a/single", params, True)
		return "".join(x[0] for x in data[0] if x and x[0]), data[2] if len(data) > 2 else ""

	# The answer is ["translated"], or [["translated", "detected language"]] for an automatic source language.
	def googleClients(self, text, source, dest):
		params = {"client": "dict-chrome-ex", "sl": source, "tl": dest, "q": text}
		data = self.fetchJson("https://clients5.google.com/translate_a/t", params, False)
		return (data[0], "") if isinstance(data[0], str) else (data[0][0], data[0][1])

	# MyMemory (no key needed) is the last resort if Google refuses to work. It only takes 500 characters at once and a
	# limited amount per day, so send the text in pieces that end at a line, a sentence or a word.
	def myMemory(self, text, source, dest):
		pair = f"{'Autodetect' if source == 'auto' else source}|{dest}"
		result = ""
		language = ""
		for piece in self.MYMEMORY_PIECES.findall(text):
			core = piece.strip()
			if core:
				data = self.fetchJson("https://api.mymemory.translated.net/get", {"q": core, "langpair": pair}, False)
				if str(data["responseStatus"]) != "200":
					raise ValueError(data.get("responseDetails"))
				start = piece.index(core)
				piece = f"{piece[:start]}{data['responseData']['translatedText']}{piece[start + len(core):]}"
				language = data["responseData"].get("detectedLanguage")
			result += piece
		return result, language

	# DeepL needs the key of an account. The texts between the separators are sent as a list.
	def deepL(self, text, source, dest):
		key = config.plugins.translator.deepl_key.value.strip()
		pieces = self.DEEPL_SEPARATORS.split(text)  # Each second one is a separator.
		texts = [x for x in range(0, len(pieces), 2) if pieces[x].strip()]
		params = {"text": [pieces[x].strip() for x in texts], "target_lang": self.DEEPL_LANGUAGES.get(dest, dest.upper())}
		if source != "auto":
			params["source_lang"] = "NB" if source == "no" else source.upper()
		host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
		data = self.fetchJson(f"https://{host}/v2/translate", params, True, [("Authorization", f"DeepL-Auth-Key {key}")])
		languages = {x.get("detected_source_language") for x in data["translations"]}
		for index, translation in zip(texts, data["translations"], strict=True):
			newLine = "\n" if pieces[index].endswith("\n") else ""
			pieces[index] = f"{translation['text']}{newLine}"
		return "".join(pieces), languages.pop() if len(languages) == 1 else ""

	def resetPauses(self, configElement=None):  # The callback of the DeepL key.
		self.pauses.clear()

	def isPaused(self, service):
		return self.pauses.get(service.__name__, 0) > monotonic()

	# Translate nothing in advance while Google refuses to work: the others have small quotas.
	def isGoogleRefusing(self):
		return self.isPaused(self.google) or self.isPaused(self.googleClients)

	# The services in the order of their use.
	def getServices(self):
		services = [self.google, self.googleClients, self.myMemory]
		if config.plugins.translator.deepl_key.value.strip():
			services.insert(0 if config.plugins.translator.deepl_use.value == "first" else 2, self.deepL)
		return sorted(services, key=self.isPaused)

	def serviceFailed(self, service, err):
		print(f"[EPGTranslator] {service.__name__}, {type(err).__name__}: {err}")
		code = getattr(err, "code", 0)
		if isinstance(err, OSError) and code != 400:  # 400: the language is not supported.
			pause = self.LONG_PAUSE if service == self.deepL and code in {403, 456} else self.PAUSE
			self.pauses[service.__name__] = monotonic() + pause
		if config.plugins.translator.showtrace.value:
			print_exc()

	# Returns the translated text, empty if no service works, and the detected language ("" = unknown).
	def translate(self, text, source, dest):
		result = ("", "")
		for service in self.getServices():
			try:
				(newText, language) = service(text, source, dest)
			except Exception as err:  # Whatever it is, try the next one.
				self.serviceFailed(service, err)
				newText = ""
			if newText:
				language = str(language or "").lower().partition("-")[0]
				result = (newText, self.DETECTED_LANGUAGES.get(language, language))
				break
		return result


class TextTranslator:
	"""Splits and joins the texts for the services. This runs in a thread, so it must not touch a cache or a screen."""

	MAX_TEXT = 7000  # The services refuse more than about 7600 URL encoded characters.
	MAX_BATCH = 6000  # For several events in one call, their texts may need more space after a change of the separators.
	RIGHT_TO_LEFT = {"ar", "fa", "ur"}

	# The separator between the texts of one call. It should survive the translation, the code can handle it if it does
	# not. "==========" or "&&&&&&&&&&" failed for some languages: only 9 of them came back, without a new line.
	SEPARATOR = "**********"
	SEPARATORS = reCompile(r"(?:^|\n)\s*\*{3,}[ \t]*(?:\n|$)")  # The number of "*" may have changed.

	# The properties in [] or () of a description, see splitProperties(). At the beginning the last group must be [], at
	# the end the first one. One whitespace next to the properties is kept by splitProperties().
	BEGIN_PROPERTIES = reCompile(r"""
		^\s*
		(                                                 # All groups:
			(?:(?:\[[^\]]*\]|\([^\)]*\))\s*)*             # [] or ()
			\[[^\]]*\]                                    # The last one is []
		)
		\s*
		(.*)                                              # The real description
		\s*$
		""", DOTALL | VERBOSE)
	END_PROPERTIES = reCompile(r"""
		(.*?)                                             # The real description (? or it takes all)
		(                                                 # All groups:
			\[[^\]]*\]                                    # The first one is []
			(?:\s*(?:\[[^\]]*\]|\([^\)]*\)))*             # [] or ()
			(?:\s*S\d+\s*Ep\d+)?                          # UK ITV can have a trailing Sn Epn
		)$
		""", DOTALL | VERBOSE)

	def __init__(self):
		self.services = TranslationServices()

	# Split a text into parts that are not longer than MAX_TEXT when they are URL encoded. The best place is the end of a line
	# or a sentence, then the end of a word. Some languages have no spaces, so split anywhere if there is none.
	def splitText(self, text):
		parts = []
		while len(quote(text)) > self.MAX_TEXT:
			size = end = 0
			while size + len(quote(text[end])) <= self.MAX_TEXT:
				size += len(quote(text[end]))
				end += 1
			head = text[:end]
			pos = max((head.rfind(x) + len(x) for x in ("\n", ". ", "! ", "? ") if x in head), default=0)
			if pos < end // 2:  # Not there, or the part would be very short.
				pos = head.rfind(" ") + 1
			if pos < end // 2:
				pos = end
			parts.append(text[:pos])
			text = text[pos:]
		return parts + [text]

	def getFailedText(self):  # The end of a text that is not or only partly translated.
		return _("...unable to translate")

	def getFailure(self):  # The result for an event, see translateBatch().
		return _("Translation error"), self.getFailedText(), False, ""

	# Returns the translated text, whether it is complete, and the detected language ("" = unknown).
	def translateText(self, text, source, dest):
		for code in ("\x8a", "\ue08a"):  # The DVB codes for a new line (estring.cpp) can become other characters.
			text = text.replace(code, "\n")
		result = ""
		languages = set()
		for part in self.splitText(text.strip()):
			core = part.strip()
			if core:
				(newText, language) = self.services.translate(core, source, dest)
				if not newText:
					return f"{result}{self.getFailedText()}", False, ""
				languages.add(language)
				start = part.index(core)  # Keep the whitespace between the parts.
				part = f"{part[:start]}{newText.strip()}{part[start + len(core):]}"
			result += part
		return result.strip(), True, languages.pop() if len(languages) == 1 else ""

	# Some descriptions (e.g. UK Freeview) contain "properties" in [], and [S,AD] (subtitles, audio description) would be
	# translated, for German to [TRAURIG]. Returns the properties in front, the description, the properties at the end.
	def splitProperties(self, descr):
		result = ("", descr.strip(), "")
		begin = self.BEGIN_PROPERTIES.match(descr) if "[" in descr[:12] else None  # Allow for an opening ().
		end = self.END_PROPERTIES.match(descr.strip()) if "]" in descr[-12:] else None  # Allow for UK ITV Sn Epn.
		if begin:
			result = (f"{begin.group(1)} ", begin.group(2), "")
		elif end:
			result = ("", end.group(1).strip(), f" {end.group(2)}")
		return result

	# Translate a list of texts, none of them empty, in one call. Returns None instead of the texts if it failed. If the
	# separators did not survive the translation the list has another length.
	def translateTexts(self, texts, source, dest):
		text = "\n".join(f"{self.SEPARATOR}\n{x}" for x in texts) if len(texts) > 1 else texts[0]
		(newText, complete, language) = self.translateText(text, source, dest)
		if not complete:
			newTexts = None
		elif len(texts) > 1:
			newTexts = [x.strip() for x in self.SEPARATORS.split(newText)[1:]]
		else:
			newTexts = [newText]
		return newTexts, language

	# As translateTexts(), but with a call for each text, so there are no separators.
	def translateSingly(self, texts, source, dest):
		newTexts = []
		language = ""
		for text in texts:
			(newText, language) = self.translateTexts([text], source, dest)
			if newText is None:
				newTexts = None
				break
			newTexts += newText
		return newTexts, language

	# Translate a list of (title, description) in one call. Returns a list of (title, description, complete, language).
	def translateBatch(self, events, source, dest):
		parts = [(x[0].strip(), *self.splitProperties(x[1])) for x in events]  # (title, begin, description, end)
		texts = []
		for part in parts:
			texts += [x for x in (part[0], part[2]) if x]
		(newTexts, language) = self.translateTexts(texts, source, dest) if texts else ([], "")
		if newTexts is not None and len(newTexts) != len(texts):
			if len(events) > 1:  # Try it event by event...
				return [self.translateBatch([x], source, dest)[0] for x in events]
			(newTexts, language) = self.translateSingly(texts, source, dest)  # ...or text by text.
		return [self.getFailure()] * len(events) if newTexts is None else self.joinResults(parts, newTexts, dest, language)

	# The translated texts in the order of the parts, together with the properties of the descriptions.
	def joinResults(self, parts, newTexts, dest, language):
		results = []
		for title, begin, descr, end in parts:
			newTitle = newTexts.pop(0) if title else ""
			newDescr = newTexts.pop(0) if descr else ""
			if dest not in self.RIGHT_TO_LEFT:  # The properties would mess up a text from right to left.
				newDescr = f"{begin}{newDescr}{end}".strip()
			results.append((newTitle, newDescr, True, language))
		return results

	# As translateBatch(), but for any number of events: as many of them in one call as fit into it.
	def translateAll(self, events, source, dest):
		results = []
		while events:
			size = count = 0
			for title, descr in events:
				size += len(quote(f"\n{self.SEPARATOR}\n{title}\n{self.SEPARATOR}\n{descr}"))
				if count and size > self.MAX_BATCH:
					break
				count += 1
			part = self.translateBatch(events[:count], source, dest)
			results += part
			events = events[count:]
			if not part[0][2]:  # The services do not work, don't try the others.
				results += [self.getFailure()] * len(events)
				break
		return results


class JobQueue:
	"""Runs the calls to the services in a thread, they can take many seconds.

	There is only one thread at a time, and only the newest job of each owner (a screen, its translation in advance, the
	infobar) waits for it. So moving quickly through the EPG does not flood the services with requests for events nobody is
	looking at any more. All of this, except for work(), runs in the main thread.
	"""

	def __init__(self):
		self.waiting = {}  # owner -> (key, work, done)
		self.running = None  # (owner, key) of the job in the thread.

	# Call work() in the thread and then done(result) in the main thread. The result is None if work() failed.
	def add(self, owner, key, work, done):
		self.waiting.pop(owner, None)
		if self.running != (owner, key):  # Else it is on its way already.
			self.waiting[owner] = (key, work, done)
			self.startNext()

	def startNext(self):
		def worker():
			try:
				result = work()
			except Exception as err:
				print(f"[EPGTranslator] translation, {type(err).__name__}: {err}")
				result = None
			reactor.callFromThread(self.finish, done, result)

		if self.running is None and self.waiting:
			owner = next(iter(self.waiting))
			(key, work, done) = self.waiting.pop(owner)
			self.running = (owner, key)
			reactor.callInThread(worker)

	def cancel(self, owner):  # Its screen is closed. A job that is already in the thread is finished.
		self.waiting.pop(owner, None)

	def finish(self, done, result):
		self.running = None
		try:
			done(result)
		finally:
			self.startNext()


class Translator:
	"""The translation of events for the screens and the infobar: destination language, caches and channel languages."""

	SAVE_INTERVAL = 1800  # Spare the flash memory. The caches are also saved when enigma2 stops.
	LANGUAGE_EVENTS = 5  # So many events in a row must have the same language until it is taken for the channel.
	LANGUAGE_DAYS = 7  # Then the language of a channel is detected again.
	LANGUAGE_MINIMUM = 30  # The language of shorter texts is not reliable.
	SIMILAR_LANGUAGES = {"bs", "hr", "sr"}  # Who reads one of them reads the others too, if it is the Latin script.
	CYRILLIC = reCompile("[\u0400-\u04ff]")

	def __init__(self):
		self.text = TextTranslator()
		self.jobs = JobQueue()
		self.cache = AutoflushCache((None, None))  # uref -> (title, description)
		self.cacheFile = resolveFilename(SCOPE_CONFIG, "epgtranslator.cache")
		self.languages = AutoflushCache(("", 0), limit=200)  # Channel -> (language, number of events)
		self.languagesFile = resolveFilename(SCOPE_CONFIG, "epgtranslator.languages")
		self.cache.load(self.cacheFile)
		self.languages.load(self.languagesFile)
		self.saved = time()
		self.dest = config.plugins.translator.destination.value
		config.plugins.translator.destination.addNotifier(self.destinationChanged, initial_call=False)
		config.plugins.translator.deepl_key.addNotifier(self.text.services.resetPauses, initial_call=False)

	def destinationChanged(self, configElement):  # Works at once, not only after a restart.
		self.dest = configElement.value

	def toggleDestination(self):
		settings = config.plugins.translator
		self.dest = settings.alternate.value if self.dest == settings.destination.value else settings.destination.value

	def saveCaches(self):
		self.saved = time()
		self.cache.save(self.cacheFile)
		self.languages.save(self.languagesFile)

	def clearCaches(self):
		self.cache.purge()
		self.languages.purge()
		self.saveCaches()

	def cleanName(self, name):
		return str(name).replace("\x86", "").replace("\x87", "")  # The DVB codes for emphasis.

	# The key for the cache. Only made here, as the screens and the infobar share the cache.
	def makeUref(self, eventId, name, dest=None):
		return f"{dest or self.dest}:{eventId}:{self.cleanName(name)}"

	# The description of an event as it is shown and translated. This must match EventViewBase.setEvent() of enigma2, so
	# that the event view can use the same cache.
	def joinDescription(self, title, short, extended):
		if short == title:
			short = ""
		return f"{short}\n{extended}" if short and extended else extended or short or ""

	# Keep a translation until the event leaves the EPG, or for the time of the setting if that is shorter. The start of a
	# recording is the start of its playback, as its own one is long ago, or None if it is unknown.
	def cacheTranslation(self, uref, title, descr, start, duration):
		now = time()
		until = now + 10800 if start is None else start + duration + 60 * config.epg.histminutes.value
		hours = config.plugins.translator.timeout_hr.value
		if hours > 0:
			until = min(until, now + 3600 * hours)
		if until <= now:  # A recording.
			until = now + 10800
		self.cache.add(uref, (title, descr), int(until))
		if abs(now - self.saved) > self.SAVE_INTERVAL:  # abs: the clock may be set after the start.
			self.saveCaches()

	def isSameLanguage(self, language, other):
		return language == other or {language, other} <= self.SIMILAR_LANGUAGES

	# Remember the language of a channel, as the services report it with each translation.
	def learnLanguage(self, name, events, results):
		name = self.cleanName(name)
		for event, result in zip(events, results):
			language = result[3]
			if name and language and len(event[1]) + len(event[2]) >= self.LANGUAGE_MINIMUM:
				(known, count) = self.languages.fetch(name)
				count = min(count + 1, self.LANGUAGE_EVENTS) if self.isSameLanguage(language, known) else 1
				self.languages.add(name, (language, count), int(time()) + 86400 * self.LANGUAGE_DAYS)

	# Is there anything to translate, or is the text in the destination language already? No call is made for this.
	def isNeeded(self, name, text, dest=None):
		dest = dest or self.dest
		source = config.plugins.translator.source.value
		if source != "auto":
			needed = source != dest
		else:
			(language, count) = self.languages.fetch(self.cleanName(name))
			known = count >= self.LANGUAGE_EVENTS and self.isSameLanguage(language, dest)
			needed = not known or (dest != "sr" and language in self.SIMILAR_LANGUAGES and self.CYRILLIC.search(text) is not None)
		return needed

	# An event of eEPGCache.lookupEvent() for translateEvents(), or None if there is nothing to translate.
	def getEvent(self, item, name, dest):
		result = None
		title = (item[EpgItem.TITLE] or "").strip()
		if title and item[EpgItem.BEGIN] is not None:
			uref = self.makeUref(item[EpgItem.ID], name, dest)
			descr = self.joinDescription(item[EpgItem.TITLE], item[EpgItem.SHORT], item[EpgItem.EXTENDED]).strip()
			if self.cache.fetch(uref)[0] is None and self.isNeeded(name, f"{title}{descr}", dest):
				result = (uref, title, descr, item[EpgItem.BEGIN], item[EpgItem.DURATION] or 0)
		return result

	# Translate events of one channel, a list of (uref, title, description, start, duration), cache the results and call
	# ready(results), see TextTranslator.translateBatch(). The name is empty for a recording: it has no channel.
	def translateEvents(self, owner, name, events, dest, ready):
		def work():
			return self.text.translateAll([x[1:3] for x in events], source, dest)

		def done(results):
			if results is None:
				results = [self.text.getFailure()] * len(events)
			for event, result in zip(events, results):
				if result[2]:
					self.cacheTranslation(event[0], result[0], result[1], event[3], event[4])
			if source == "auto":
				self.learnLanguage(name, events, results)
			ready(results)

		source = config.plugins.translator.source.value
		self.jobs.add(owner, events[0][0], work, done)


translator = Translator()
