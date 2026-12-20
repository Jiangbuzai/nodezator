### standard library import
from collections import ChainMap


### local imports

from .config import DATA_DIR

from .userprefsman.main import USER_PREFS

from .ourstdlibs.pyl import load_pyl

from .ourstdlibs.treeutils import merge_nested_dicts

from .ourstdlibs.collections.nestedfromdict import NestedObjectFromDict


### map of available languages to the name of the directory
### in which their locale data is stored

LANGUAGE_TO_DIRNAME = {
    "English": "en_us",
    "简体中文": "zh_cn",
    "Português do Brasil": "pt_br",
}


### flag indicating whether the interface language is
### Simplified Chinese (useful for layout decisions, since
### Chinese characters are wider than Latin ones)
IS_CHINESE = USER_PREFS["LANGUAGE"] == "简体中文"


### first load English translation data; we use it as
### fallback in case a translation isn't found

lang_dirname = "en_us"

LANG_DEPENDENT_DATA_DIR = DATA_DIR / "locale" / "en_us"

DIALOGS_MAP = load_pyl(LANG_DEPENDENT_DATA_DIR / "dialogs_map.pyl")

STATUS_MESSAGES_MAP = load_pyl(LANG_DEPENDENT_DATA_DIR / "status_messages_map.pyl")

TRANSLATION_MAP = load_pyl(LANG_DEPENDENT_DATA_DIR / "translations_map.pyl")

PHRASES_MAP = {}


### now, if the language chosen is 'English', we don't
### need to do further loading and processing of maps,
###
### if it isn't though, the "if block" below is executed
### and the maps for the chosen language are loaded and
### used as the first links in collections.ChainMap
### instances, using the english maps and the "fallback"
### links

if USER_PREFS["LANGUAGE"] != "English":

    lang_dirname = LANGUAGE_TO_DIRNAME.get(
        USER_PREFS["LANGUAGE"],
        "en_us",
    )

    if lang_dirname != "en_us":

        ###

        LANG_DEPENDENT_DATA_DIR = DATA_DIR / "locale" / lang_dirname

        ###

        DIALOGS_MAP = ChainMap(
            load_pyl(LANG_DEPENDENT_DATA_DIR / "dialogs_map.pyl"),
            DIALOGS_MAP,
        )

        ###

        STATUS_MESSAGES_MAP = ChainMap(
            load_pyl(LANG_DEPENDENT_DATA_DIR / "status_messages_map.pyl"),
            STATUS_MESSAGES_MAP,
        )

        ###

        TRANSLATION_MAP = merge_nested_dicts(
            load_pyl(LANG_DEPENDENT_DATA_DIR / "translations_map.pyl"),
            TRANSLATION_MAP,
        )

        ### phrase map: maps plain English UI phrases (as
        ### written in the source code) to their translation;
        ### used by the tr() function below so that text
        ### which isn't part of the nested translation maps
        ### can also be translated
        try:
            PHRASES_MAP = load_pyl(LANG_DEPENDENT_DATA_DIR / "phrases_map.pyl")
        except Exception:
            PHRASES_MAP = {}

### finally, we convert the translations map into a
### special object instance which simply allows
### us to access the original map keys using dot notation
TRANSLATION_HOLDER = NestedObjectFromDict(TRANSLATION_MAP)


def tr(text):
    """Return translated version of the given UI phrase.

    If no translation is available for the phrase (or if
    the current language is English), the original text is
    returned unchanged.

    Parameters
    ==========
    text (string)
        English phrase used as key in the phrases map.
    """
    if not PHRASES_MAP:
        return text

    translated = PHRASES_MAP.get(text)

    return text if translated is None else translated


def trf(text, *args):
    """Translate phrase and format it with given arguments."""
    return tr(text).format(*args)