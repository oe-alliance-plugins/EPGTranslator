# Based on the Translator plugin by Kashmir, reworked for OpenViX by Gordon Lack.
# License: see the file LICENSE.
from sys import modules

from Components.config import ConfigInteger, ConfigPassword, ConfigSelection, ConfigSubsection, ConfigYesNo, config
from Plugins.Plugin import PluginDescriptor

from . import _

# Loaded at the start of enigma2: only the settings and the menu entries. The other modules are imported when they are needed:
# eventview.py and infobar.py extend enigma2 at its start, ui.py is loaded when the plugin is opened, and translator.py when
# something is translated for the first time.

LANGUAGES = sorted([
	("af", _("Afrikaans")), ("sq", _("Albanian")), ("ar", _("Arabic")),
	("az", _("Azerbaijani")), ("eu", _("Basque")), ("be", _("Belarusian")),
	("bs", _("Bosnian")), ("bg", _("Bulgarian")), ("ca", _("Catalan")),
	("ceb", _("Cebuano")), ("hr", _("Croatian")), ("cs", _("Czech")),
	("da", _("Danish")), ("nl", _("Dutch")), ("en", _("English")),
	("et", _("Estonian")), ("tl", _("Filipino")), ("fi", _("Finnish")),
	("fr", _("French")), ("gl", _("Galician")), ("de", _("German")),
	("el", _("Greek")), ("ht", _("Haitian Creole")), ("hu", _("Hungarian")),
	("is", _("Icelandic")), ("id", _("Indonesian")), ("ga", _("Irish")),
	("it", _("Italian")), ("jw", _("Javanese")), ("lv", _("Latvian")),
	("lt", _("Lithuanian")), ("mk", _("Macedonian")), ("ms", _("Malay")),
	("mt", _("Maltese")), ("no", _("Norwegian")), ("fa", _("Persian")),
	("pl", _("Polish")), ("pt", _("Portuguese")), ("ro", _("Romanian")),
	("ru", _("Russian")), ("sr", _("Serbian")), ("sk", _("Slovak")),
	("sl", _("Slovenian")), ("es", _("Spanish")), ("sw", _("Swahili")),
	("sv", _("Swedish")), ("tr", _("Turkish")), ("uk", _("Ukrainian")),
	("ur", _("Urdu")), ("vi", _("Vietnamese")), ("cy", _("Welsh"))
], key=lambda x: x[1])

config.plugins.translator = ConfigSubsection()
config.plugins.translator.source = ConfigSelection(default="auto", choices=[("auto", _("Detect Language"))] + LANGUAGES)
config.plugins.translator.destination = ConfigSelection(default="en", choices=LANGUAGES)
config.plugins.translator.alternate = ConfigSelection(default="en", choices=LANGUAGES)
config.plugins.translator.start_EV_trans = ConfigYesNo(default=False)
config.plugins.translator.timeout_hr = ConfigInteger(0, (0, 350))
config.plugins.translator.showsource = ConfigSelection(default="yes", choices=[("yes", _("Yes")), ("no", _("No"))])
config.plugins.translator.showtrace = ConfigYesNo(default=False)
config.plugins.translator.infobar = ConfigYesNo(default=False)
config.plugins.translator.prefetch = ConfigInteger(4, (0, 9))
config.plugins.translator.deepl_key = ConfigPassword(default="", fixed_size=False)
config.plugins.translator.deepl_use = ConfigSelection(default="first", choices=[("first", _("Before Google")), ("fallback", _("Only if Google does not work"))])


def autostart(reason, **kwargs):
	if reason == 0:
		from .eventview import EventViewTranslation
		from .infobar import infoBarTranslation
		EventViewTranslation.install()
		infoBarTranslation.install()
	elif f"{__package__}.translator" in modules:  # Enigma2 stops. Without the module there is nothing to save.
		from .translator import translator
		translator.saveCaches()


def main(session, **kwargs):
	from .ui import TranslatorMain

	def closed(reopen=False):
		if reopen:  # With changed settings.
			session.openWithCallback(closed, TranslatorMain)

	closed(True)


def Plugins(**kwargs):
	return [
		PluginDescriptor(name=_("EPG Translator"), description=_("Translate your EPG"), where=[PluginDescriptor.WHERE_PLUGINMENU], icon="plugin.png", fnc=main),
		PluginDescriptor(name=_("EPG Translator"), description=_("Translate your EPG"), where=[PluginDescriptor.WHERE_EXTENSIONSMENU], fnc=main),
		PluginDescriptor(name=_("EPG Translator"), description=_("Translate your EPG"), where=[PluginDescriptor.WHERE_EVENTINFO], fnc=main),
		PluginDescriptor(name=_("EPG Translator"), description=_("Translate your EPG"), where=[PluginDescriptor.WHERE_AUTOSTART], fnc=autostart)
	]
