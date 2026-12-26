# The information screen. Loaded when it is opened.
from os.path import join

from Components.ActionMap import HelpableActionMap
from Components.Label import Label
from Components.Language import language
from Components.Sources.StaticText import StaticText
from Screens.HelpMenu import HelpableScreen
from Screens.Screen import Screen

from . import PLUGINPATH, _, __version__
from .translator import translator


class TranslatorAbout(Screen, HelpableScreen):
	"""The keys, the translation services and the contributors. For skinners: "title", "usage", "status", "credits"."""

	AUTHORS = "Kashmir, Gordon Lack"
	CONTRIBUTORS = "AbuBaniaz, Huevos, jbleyel, Masta2002, Orlandoxx, Rob van der Does"
	LICENSE = "GPLv2"
	SOURCE = "github.com/oe-alliance-plugins/EPGTranslator"

	active = False  # A class variable, as enigma2 removes those of the instance when the screen is closed.
	usage = {}  # The keys for languages without a translation in the plugin, from the translation service.

	def __init__(self, session):
		# The old names of the attributes: OpenViX does not know the new ones.
		self.skin = f"""
	<screen name="TranslatorAbout" position="center,center" size="900,600" resolution="1280,720">
		<ePixmap pixmap="{join(PLUGINPATH, "plugin.png")}" position="20,15" size="125,50" alphatest="blend" scale="1" />
		<widget name="title" position="165,10" size="715,60" font="Regular;22" valign="center" />
		<widget name="usage" position="20,80" size="860,280" font="Regular;20" />
		<widget name="status" position="20,370" size="860,84" font="Regular;20" />
		<widget name="credits" position="20,464" size="860,84" font="Regular;18" />
		<widget source="key_red" render="Label" position="10,555" size="180,40" font="Regular;20" valign="center" halign="center" backgroundColor="#009f1313" foregroundColor="#00ffffff" />
	</screen>"""
		Screen.__init__(self, session)
		HelpableScreen.__init__(self)
		self.skinName = "TranslatorAbout"
		self.setTitle(_("About EPG Translator"))
		self["title"] = Label("\n".join((_("EPG Translator") + f" {__version__}", _("Translate your EPG"))))
		self["usage"] = Label("")
		self["status"] = Label(self.getStatus())
		self["credits"] = Label("\n".join((
			_("Authors: %s") % self.AUTHORS,
			_("Contributors: %s") % self.CONTRIBUTORS,
			_("License: %s, source code: %s") % (self.LICENSE, self.SOURCE)
		)))
		self["key_red"] = StaticText(_("Close"))
		self["actions"] = HelpableActionMap(self, ["OkCancelActions", "ColorActions"], {
			"ok": (self.close, _("Close the screen")),
			"cancel": (self.close, _("Close the screen")),
			"red": (self.close, _("Close the screen"))
		}, prio=0, description=_("EPG Translator Actions"))
		self.active = True
		self.showUsage()

	def showUsage(self):
		def done(result):
			if result and result[1]:
				self.usage[guiLanguage] = result[0]
				if self.active:
					self["usage"].setText(result[0])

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
		translated = guiLanguage == "en" or not text.startswith("Inside Plugin:")
		self["usage"].setText(text if translated else self.usage.get(guiLanguage, text))
		if not translated and guiLanguage not in self.usage:  # The plugin has no translation, so ask a translation service.
			translator.jobs.add("help", guiLanguage, lambda: translator.text.translateText(text, "en", guiLanguage), done)

	def getStatus(self):
		services = translator.text.services
		names = {}  # Google is used in two ways. The one that works comes first.
		for service in services.getServices():
			name = services.NAMES[service.__name__]
			names.setdefault(name, _("%s (paused)") % name if services.isPaused(service) else name)
		return "\n".join((
			_("Translation services: %s") % ", ".join(names.values()),
			_("Translations in the cache: %d") % len(translator.cache.cache),
			_("Channels with a known language: %d") % len(translator.languages.cache)
		))
