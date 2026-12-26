# The screens of the plugin. Loaded when the plugin is opened.
from os import stat
from time import localtime, strftime, time

from enigma import eEPGCache, eServiceReference, iPlayableService, iServiceInformation

from Components.ActionMap import HelpableActionMap
from Components.config import config
from Components.Label import Label
from Components.Language import language
from Components.ScrollLabel import ScrollLabel
from Components.ServiceEventTracker import ServiceEventTracker
from Components.Sources.StaticText import StaticText
from Screens.HelpMenu import HelpableScreen
from Screens.InfoBar import InfoBar
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from Screens.Setup import Setup
from Screens.VirtualKeyBoard import VirtualKeyBoard
from ServiceReference import ServiceReference

from . import PLUGINPATH, PluginLanguageDomain, _, __version__
from .plugin import LANGUAGES
from .Skin import MySD  # The skin is for Full HD, enigma2 scales it.
from .translator import EpgItem, translator


class TranslatorConfig(Setup):
	def __init__(self, session):
		# The language domain without a keyword: updatepot.sh searches the sources for its assignment.
		Setup.__init__(self, session, "TranslatorConfig", "Extensions/EPGTranslator", PluginLanguageDomain)
		self.setTitle(_("EPG Translator Setup - ") + __version__)


class TranslatorMain(Screen, HelpableScreen):
	# What the screen is to show: the key of an event or a text. A translation that arrives for anything else is outdated.
	# This is a class variable as enigma2 removes those of the instance when the screen is closed.
	wanted = None

	# The help for languages without a translation in the plugin, from the translation service. It is kept for re-use.
	helptext = {}

	def __init__(self, session):
		self.showsource = config.plugins.translator.showsource.value
		size = MySD.tmyes if self.showsource == "yes" else MySD.tmno
		self.skin = MySD.TranslatorMain_skin.replace("{size}", size).replace("{plug_loc}", PLUGINPATH.rstrip("/"))
		Screen.__init__(self, session)
		HelpableScreen.__init__(self)
		self.hideflag = True
		self.max = 1
		self.count = 0  # The position in self.list.
		self.list = []
		self.event = None
		self.original = ("", "")
		self.requested = False  # The user wants the translation, whatever the language of the event is.
		self["from_lang"] = Label("")
		self["timing"] = Label("")
		self["u_title"] = Label("")
		self["u_descr"] = ScrollLabel("")
		if self.showsource == "yes":  # Else the upper texts use all of the screen.
			self["to_lang"] = Label("")
			self["l_title"] = Label("")
			self["l_descr"] = ScrollLabel("")
		actions = {
			"ok": (self.get_text, _("Access text translator")),
			"cancel": (self.exit, _("Close plugin")),
			"down": (self.down, _("Scroll translated text down")),
			"up": (self.up, _("Scroll translated text up")),
			"red": (self.refresh, _("Refresh EPG")),
			"green": (self.showInfo, _("Show plugin info")),
			"yellow": (self.clear_cache, _("Clear cache")),
			"blue": (self.hideScreen, _("Hide screen")),
			"menu": (self.config, _("Access plugin setup")),
			"info": (self.showInfo, _("Show plugin info")),
			"back": (self.toggle_trans, _("Toggle language"))
		}
		# While a recording is played the keys for the service and the event are not used, and the service does not change.
		# isPlayback() of the service reference exists only in OpenViX.
		self.inPlayBack = self.session.nav.getCurrentService() is not None and "0:0:0:0:0:0:0:0:0" in self.My_Sref().toCompareString()
		self.setServiceTitle()
		if not self.inPlayBack:
			actions.update({
				"right": (self.rightDown, _("Next EPG event")),
				"left": (self.leftUp, _("Previous EPG event")),
				"zapdown": (self.zapDown, _("Zap down")),
				"zapup": (self.zapUp, _("Zap up"))
			})
			# getEPG() is called after the service has changed, even if there is a question about timeshift before.
			self.eventTracker = ServiceEventTracker(screen=self, eventmap={iPlayableService.evTunedIn: self.serviceTuned})
		self["actions"] = HelpableActionMap(self, ["EPGTranslatorActions"], actions, -1, description=_("EPG Translator Actions"))
		self.onLayoutFinish.append(self.onLayoutFinished)
		self.onClose.append(self.forget)
		self["key_blue"] = StaticText(_("Hide"))
		self["key_yellow"] = StaticText(_("Clear cache"))
		self["key_red"] = StaticText(_("Refresh EPG"))
		self["key_green"] = StaticText(_("Info"))
		self["key_ok"] = StaticText(_("Text input"))
		self["key_back"] = StaticText(_("Toggle language"))
		self["key_menu"] = StaticText(_("MENU"))

	def onLayoutFinished(self):
		if self.showsource == "yes":
			source = config.plugins.translator.source.value
			self["from_lang"].setText(_("Original") if source == "auto" else dict(LANGUAGES).get(source, source))
		self.showDestination()
		self.getEPG()

	def showDestination(self):
		self["to_lang" if self.showsource == "yes" else "from_lang"].setText(dict(LANGUAGES).get(translator.dest, translator.dest))

	def forget(self):  # The screen is closed: ignore a translation that is still on its way.
		self.wanted = None

	def serviceTuned(self):
		self.setServiceTitle()
		self.getEPG()

	def My_Sref(self):  # The reference of the current service, an invalid one if there is none.
		service = self.session.nav.getCurrentService()
		info = service and service.info()
		return eServiceReference(info and info.getInfoString(iServiceInformation.sServiceref) or "")

	def setServiceTitle(self):
		name = ServiceReference(self.My_Sref()).getServiceName()
		self.setTitle(_("EPG Translator") + (f" - {name}" if name else ""))

	def get_text(self):
		self.session.openWithCallback(self.translateText, VirtualKeyBoard, title=_("Text Translator:"), text="")

	def clear_cache(self):
		translator.clearCaches()
		self.session.open(MessageBox, _("Cache cleared"), MessageBox.TYPE_INFO, close_on_any_key=True)

	# Translate a text that was entered with the virtual keyboard.
	def translateText(self, text):
		def done(result):
			if self.wanted == key:
				self.showTexts("", text, "", result[0] if result else translator.text.FAILED)

		text = (text or "").strip()
		if text:
			self.setTitle(_("Text Translator"))
			self["timing"].setText(_("On-line translation"))
			source = config.plugins.translator.source.value
			dest = translator.dest
			self.wanted = key = (dest, text)
			self.showTexts("", text, "", _("Translating..."))
			translator.jobs.add(id(self), key, lambda: translator.text.translateText(text, source, dest), done)

	def showTexts(self, title, descr, newTitle, newDescr):
		if self.showsource == "yes":
			self["u_title"].setText(title)
			self["u_descr"].setText(descr)
			self["l_title"].setText(newTitle)
			self["l_descr"].setText(newDescr)
		else:
			self["u_title"].setText(newTitle)
			self["u_descr"].setText(newDescr)

	def translateEPG(self, title, descr):
		def ready(results):
			if self.wanted == uref:
				(newTitle, newDescr, complete) = results[0][:3]
				self.showTexts(title, descr, newTitle, newDescr)
				if complete:
					self.prefetch()

		title = (title or "").strip()
		descr = (descr or "").strip()
		if not title and not descr:  # No EPG for this channel.
			self.wanted = None
			self["timing"].setText("")
			self.showTexts("", "", "", _("Press red button to refresh EPG"))
			return
		# The start and the duration have their own field and are never translated. A recording may have no start.
		begin = duration = ""
		if self.event[EpgItem.BEGIN]:
			begin = strftime("%a %Y-%m-%d %H:%M", localtime(self.event[EpgItem.BEGIN]))
		if self.event[EpgItem.DURATION]:
			(hours, minutes) = divmod(self.event[EpgItem.DURATION] // 60, 60)
			duration = f"{hours}h {minutes}m" if hours else f"{minutes}m"
		self["timing"].setText(" - ".join(x for x in (begin, duration) if x))
		name = self.event[EpgItem.NAME]
		channel = "" if self.inPlayBack else name  # The name of a recording is its title.
		self.wanted = uref = translator.makeUref(self.event[EpgItem.ID], name)
		self.original = (title, descr)
		(newTitle, newDescr) = translator.cache.fetch(uref)
		if newDescr is not None:
			self.showTexts(title, descr, newTitle, newDescr)
			self.prefetch()
		elif self.requested or translator.isNeeded(channel, f"{title}{descr}"):
			start = self.event[EpgItem.PLAY_BEGIN if len(self.event) > EpgItem.PLAY_BEGIN else EpgItem.BEGIN]
			self.showTexts(title, descr, _("Translating..."), "")
			translator.translateEvents(id(self), channel, [(uref, title, descr, start, self.event[EpgItem.DURATION])], translator.dest, ready)
		else:  # It is in the destination language already.
			self.showTexts(title, descr, title, descr)

	# Translate the next events in advance, all of them in one call. Nothing to do as long as the next one is in the cache.
	def prefetch(self):
		def ready(results):
			# The user may have moved on to one of these events in the meantime.
			if self.wanted is not None and id(self) in translator.jobs.waiting:
				(newTitle, newDescr) = translator.cache.fetch(self.wanted)
				if newDescr is not None:
					del translator.jobs.waiting[id(self)]
					self.showTexts(self.original[0], self.original[1], newTitle, newDescr)
					self.prefetch()

		items = self.list[self.count + 1:self.count + 1 + config.plugins.translator.prefetch.value]
		if items and not translator.text.services.isGoogleRefusing():
			events = [translator.getEvent(x, x[EpgItem.NAME], translator.dest) for x in items]
			if events[0]:
				translator.translateEvents((id(self), "prefetch"), items[0][EpgItem.NAME], [x for x in events if x], translator.dest, ready)

	def refresh(self):  # The way to translate an event in another language than the other ones of its channel.
		self.requested = True
		self.getEPG()
		self.requested = False

	# Fill self.list from the EPG cache of enigma2, or with the event of the recording.
	def getEPG(self):
		self.max = 1
		self.count = 0
		self.list = []
		if self.inPlayBack:
			self.list = [self.getRecording()]
		else:
			# The same EPG as enigma2 shows, so it starts config.epg.histminutes before now, and ends in 14 days.
			now = int(time())
			begin = now - 60 * int(config.epg.histminutes.value)
			self.list = eEPGCache.getInstance().lookupEvent([EpgItem.OPTIONS, (self.My_Sref().toCompareString(), 0, begin, 1440 * 14)]) or []
			self.max = max(1, len(self.list))
			for index in range(1, len(self.list)):  # Start with the current event, the last one before the future ones.
				if self.list[index][EpgItem.BEGIN] > now:
					break
				self.count = index
		self.showEPG()

	# The event of a recording, in the order of EpgItem. There is no EPG cache for it, and a downloaded file has no event.
	def getRecording(self):
		service = self.session.nav.getCurrentService()
		info = service and service.info()
		event = info and info.getEvent(0)
		if event:
			name = event.getEventName()
			recording = [event.getBeginTime(), event.getDuration(), name, event.getShortDescription(), event.getExtendedDescription(), event.getEventId(), name]
		else:
			recording = [None, 0, _("Unknown title"), "", _("Description unavailable"), None, _("Recording")]
		if recording[EpgItem.ID] is None:  # Another unique ID instead.
			try:
				status = stat(self.session.nav.getCurrentlyPlayingServiceOrGroup().getPath())
				recording[EpgItem.ID] = f"{status.st_dev}:{status.st_ino}"
			except (OSError, AttributeError):
				recording[EpgItem.ID] = str(int(time()))
		if event:
			# The start of the playback is needed for the timeout of the cache. The position is in units of 1/90000 s.
			seek = service.seek()
			(error, position) = seek.getPlayPosition() if seek else (True, 0)
			if not error:
				recording.append(int(time() - position / 90000))
		return tuple(recording)

	def showEPG(self):
		if self.list:
			self.event = self.list[self.count]
			(title, short, extended) = self.event[EpgItem.TITLE:EpgItem.EXTENDED + 1]
			self.translateEPG(title, translator.joinDescription(title, short, extended))
		else:
			self.translateEPG("", "")

	def leftUp(self):
		self.count = max(self.count - 1, 0)
		self.showEPG()

	def rightDown(self):
		self.count = min(self.count + 1, self.max - 1)
		self.showEPG()

	def up(self):
		self["u_descr"].pageUp()
		if "l_descr" in self:
			self["l_descr"].pageUp()

	def down(self):
		self["u_descr"].pageDown()
		if "l_descr" in self:
			self["l_descr"].pageDown()

	def zapUp(self):
		if InfoBar.instance:
			InfoBar.instance.zapUp()

	def zapDown(self):
		if InfoBar.instance:
			InfoBar.instance.zapDown()

	def showInfo(self):
		def done(result):
			if result and result[1]:
				self.helptext[guiLanguage] = result[0]
				self.openInfo(result[0])
			else:
				self.openInfo(text)

		text = _("""Inside Plugin:
Left <-> Right : <-> +- EPG Event
Ok : enter text to translate
Bouquet : +- Zap
Menu : Setup
Blue: Hide screen
Yellow: Clear cache
Red: Refresh EPG
Back: Toggle primary/alternate language""")
		guiLanguage = language.getActiveLanguage().split("_")[0]
		if guiLanguage == "en" or not text.startswith("Inside Plugin:"):
			self.openInfo(text)
		elif guiLanguage in self.helptext:
			self.openInfo(self.helptext[guiLanguage])
		else:  # The plugin has no translation, so get it from the translation service.
			translator.jobs.add("help", guiLanguage, lambda: translator.text.translateText(text, "en", guiLanguage), done)

	def openInfo(self, text):
		if getattr(self, "execing", False):  # Not closed or below another screen by now.
			text = _("EPG Translator version: ") + __version__ + "\n\n" + text
			self.session.open(MessageBox, text, MessageBox.TYPE_INFO, close_on_any_key=True)

	def toggle_trans(self):
		translator.toggleDestination()
		self.showDestination()
		self.showEPG()

	def config(self):
		self.session.openWithCallback(self.configClosed, TranslatorConfig)

	def configClosed(self, *retval):  # The settings change the layout, so open the screen again.
		self.exit(reopen=True)

	def hideScreen(self):
		try:
			with open("/proc/stb/video/alpha", "w") as f:
				for step in range(41):
					f.write("%i" % (config.av.osd_alpha.value * (40 - step if self.hideflag else step) / 40))
					f.flush()  # Each step is a change of the transparency.
		except (OSError, AttributeError, KeyError):  # No alpha control in this box or image.
			if self.hideflag:
				self.hide()
			else:
				self.show()
		self.hideflag = not self.hideflag

	def exit(self, reopen=False):
		if self.hideflag is False:
			try:
				with open("/proc/stb/video/alpha", "w") as f:
					f.write("%i" % config.av.osd_alpha.value)
			except (OSError, AttributeError, KeyError):
				pass
		self.close(reopen)
