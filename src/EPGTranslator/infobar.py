# The translated Now/Next titles in the infobar. Loaded at the start of enigma2, as EventInfo is extended here. The translator
# itself is only imported when the setting is switched on.
from time import monotonic, time
from traceback import print_exc
from weakref import WeakSet

from enigma import eEPGCache, eServiceReference, eTimer, iServiceInformation

from ServiceReference import ServiceReference
from Components.config import config
from Components.Element import cached
from Components.Sources.EventInfo import EventInfo


class TranslatedEvent:
	"""An event with another title, everything else is from the original."""

	def __init__(self, event, title):
		self.event = event
		self.title = title

	def getEventName(self):
		return self.title

	def __getattr__(self, name):
		return getattr(self.event, name)


class InfoBarTranslation:
	"""All skins get their events from EventInfo (session.Event_Now and session.Event_Next). So the title is replaced there,
	whatever the skin does with it. The original title is shown until the translation arrives."""

	FAILURE_PAUSE = 300

	def __init__(self):
		self.originalGetEvent = None
		self.sources = WeakSet()  # The EventInfo objects to update.
		self.events = {}  # The events to translate: uref -> see Translator.translateEvents().
		self.channel = None  # (name, destination language) of these events.
		self.navigation = None
		self.timer = None  # Collects the events and waits for the end of zapping.
		self.busy = False
		self.pauseEnd = 0  # Don't try again before this time after a failure.

	def install(self):
		@cached  # All converters of a skin ask for the same event.
		def getTranslatedEvent(eventInfo):
			return self.getEvent(eventInfo)

		if self.originalGetEvent is None:
			self.timer = eTimer()
			self.timer.callback.append(self.translate)
			self.originalGetEvent = EventInfo.getEvent
			EventInfo.getEvent = getTranslatedEvent
			EventInfo.event = property(getTranslatedEvent)
			# Not for each step through the choices, but when the settings are saved.
			config.plugins.translator.destination.addNotifier(self.refresh, initial_call=False, immediate_feedback=False)
			config.plugins.translator.infobar.addNotifier(self.refresh, initial_call=False, immediate_feedback=False)

	def getEvent(self, eventInfo):
		event = self.originalGetEvent(eventInfo)
		self.sources.add(eventInfo)
		if event and config.plugins.translator.infobar.value:
			try:
				title = self.getTitle(eventInfo, event)
				if title:
					event = TranslatedEvent(event, title)
			except Exception as err:  # Never harm the infobar.
				print(f"[EPGTranslator] infobar, {type(err).__name__}: {err}")
				if config.plugins.translator.showtrace.value:
					print_exc()
		return event

	# The translated title of an event, or None if there is none (yet).
	def getTitle(self, eventInfo, event):
		from .translator import translator  # Not loaded while the setting is switched off.
		result = None
		self.navigation = eventInfo.navcore
		if event.getEventId() and event.getEventName():
			ref = getattr(eventInfo, "_EventInfo__service", None)  # Set if it is not the current service.
			if not isinstance(ref, eServiceReference):
				ref = self.getCurrentReference(self.navigation)
			dest = config.plugins.translator.destination.value
			name = ServiceReference(ref).getServiceName()
			uref = translator.makeUref(event.getEventId(), name, dest)
			result = translator.cache.fetch(uref)[0]
			if result is None and monotonic() >= self.pauseEnd:
				self.addEvent(translator, uref, name, dest, event)
		return result

	# The reference of the current service, an invalid one if there is none. While zapping the navigation has the reference of the
	# new service already, but EventInfo still returns the events of the previous one. So ask the service itself, as EventInfo.
	def getCurrentReference(self, navigation):
		service = navigation.getCurrentService()
		info = service and service.info()
		return eServiceReference(info and info.getInfoString(iServiceInformation.sServiceref) or "")

	# Collect the events to translate until the timer ends.
	def addEvent(self, translator, uref, name, dest, event):
		title = event.getEventName()
		descr = translator.joinDescription(title, event.getShortDescription(), event.getExtendedDescription())
		if translator.isNeeded(name, f"{title}{descr}", dest):
			if self.channel != (name, dest):
				self.channel = (name, dest)
				self.events.clear()
			self.events[uref] = (uref, title, descr, event.getBeginTime(), event.getDuration())
			if not self.busy and not self.timer.isActive():
				self.timer.start(1500, True)

	# Translate the events of the infobar and the following ones.
	def translate(self):
		from .translator import translator  # It is already loaded here, and in getUpcomingEvents().
		if self.events and not self.busy:
			(name, dest) = self.channel
			events = [x for x in self.events.values() if translator.cache.fetch(x[0])[0] is None]
			self.events.clear()
			if events:
				events += self.getUpcomingEvents(name, dest, {x[0] for x in events})
				self.busy = True
				translator.translateEvents("infobar", name, events, dest, self.ready)

	# The next events of the current service that are not translated yet.
	def getUpcomingEvents(self, name, dest, known):
		from .translator import EpgItem, translator
		events = []
		count = config.plugins.translator.prefetch.value
		service = self.getCurrentReference(self.navigation)
		if count and not translator.text.services.isGoogleRefusing() and ServiceReference(service).getServiceName() == name:
			items = eEPGCache.getInstance().lookupEvent([EpgItem.OPTIONS, (service.toCompareString(), 0, int(time()), 1440)]) or []
			events = [translator.getEvent(x, name, dest) for x in items[:count + 2]]  # 2: now and next.
		return [x for x in events if x and x[0] not in known]

	def ready(self, results):
		self.busy = False
		if not all(x[2] for x in results):
			self.pauseEnd = monotonic() + self.FAILURE_PAUSE
		self.refresh()

	# Let the infobar ask for its events again.
	def refresh(self, configElement=None):
		for eventInfo in list(self.sources):
			eventInfo.changed((eventInfo.CHANGED_ALL,))


infoBarTranslation = InfoBarTranslation()
