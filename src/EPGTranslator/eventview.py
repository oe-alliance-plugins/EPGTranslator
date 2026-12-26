# The translation in the event view of enigma2, switched with the TEXT key. Loaded at the start of enigma2, as the event view
# gets its additional keys and functions here. The translator itself is only imported when something is translated.
from Components.ActionMap import ActionMap
from Components.config import config
from Components.Sources.StaticText import StaticText
from Screens.EventView import EventViewBase

from . import _


class EventViewTranslation:
	"""Functions for EventViewBase: self is the event view, except for install()."""

	originalInit = None
	originalSetEvent = None

	@classmethod
	def install(cls):
		if cls.originalInit is None:
			cls.originalInit = EventViewBase.__init__
			cls.originalSetEvent = EventViewBase.setEvent
			EventViewBase.__init__ = cls.initView
			EventViewBase.setEvent = cls.setEvent
			EventViewBase.EPGTr_ToggleMode = cls.toggleMode
			EventViewBase.EPGTr_ToggleView = cls.toggleView
			EventViewBase.EPGTr_forget = cls.forget
			EventViewBase.EPGTr_show = cls.show
			EventViewBase.EPGTr_translating = False
			EventViewBase.EPGTr_skipped = False  # Not translated, as it is in the destination language already.
			EventViewBase.EPGTr_requested = False  # The user wants the translation nevertheless.
			EventViewBase.EPGTr_wanted = None  # The key of the event whose translation is awaited.

	def initView(self, *args, **kwargs):
		EventViewTranslation.originalInit(self, *args, **kwargs)
		self["EPGTrans"] = ActionMap(["EventViewActions"], {
			"text": self.EPGTr_ToggleMode,
			"back": self.EPGTr_ToggleView
		})
		self["key_text"] = StaticText(_("Toggle translation"))
		self["key_back"] = StaticText(_("Toggle language"))
		self.EPGTr_translating = config.plugins.translator.start_EV_trans.value
		self.onClose.append(self.EPGTr_forget)

	def toggleMode(self):
		self.EPGTr_translating = self.EPGTr_skipped or not self.EPGTr_translating
		self.EPGTr_requested = self.EPGTr_translating
		self.setEvent(self.event)  # Not our own function: other plugins may have replaced it as well.
		self.EPGTr_requested = False

	def toggleView(self):
		from .translator import translator  # Not loaded before something is translated.
		translator.toggleDestination()
		self.setEvent(self.event)

	def forget(self):  # The screen is closed: ignore a translation that is still on its way.
		if self.EPGTr_wanted is not None:
			from .translator import translator  # It is already loaded in this case.
			translator.jobs.cancel(id(self))
			self.EPGTr_wanted = None

	def setEvent(self, event):
		def ready(results):
			if self.EPGTr_wanted == uref:
				self.EPGTr_show(results[0][0], results[0][1])

		EventViewTranslation.originalSetEvent(self, event)
		self.EPGTr_wanted = None  # Ignore a translation of the previous event.
		self.EPGTr_skipped = False
		if self.EPGTr_translating and event is not None and hasattr(event, "getEventName"):
			from .translator import translator  # Not loaded before something is translated.
			name = self.currentService.getServiceName()
			uref = translator.makeUref(event.getEventId(), name)
			(newTitle, newDescr) = translator.cache.fetch(uref)
			if newDescr is not None:
				self.EPGTr_show(newTitle, newDescr)
			else:
				# The original function has set the title and the description in all images. They stay until the
				# translation arrives.
				title = self.getTitle().strip()
				descr = self["FullDescription"].getText().strip()
				if self.EPGTr_requested or translator.isNeeded(name, f"{title}{descr}"):
					self.EPGTr_wanted = uref
					translator.translateEvents(id(self), name, [(uref, title, descr, event.getBeginTime(), event.getDuration())], translator.dest, ready)
				else:
					self.EPGTr_skipped = True

	# Skins and images use different fields for the texts:
	#   epg_description         title + description     all
	#   FullDescription         description             all
	#   setTitle()              title                   all
	#   epg_eventname           title                   OpenViX
	#   summary_description     description             OpenViX
	def show(self, title, descr):
		from .translator import translator  # It is already loaded here.
		separator = "\n\n"
		rightToLeft = translator.text.RIGHT_TO_LEFT
		if (translator.dest in rightToLeft) != (config.plugins.translator.source.value in rightToLeft):
			separator = "\n"  # A new line in front of the description helps if the directions differ.
			descr = f"\n{descr}"
		for name, text in (("epg_description", f"{title}{separator}{descr}"), ("epg_eventname", title), ("summary_description", descr), ("FullDescription", descr)):
			if name in self:
				self[name].setText(text)
		self.setTitle(title)
