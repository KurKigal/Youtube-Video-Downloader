from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import re

from PySide6.QtCore import QLibraryInfo, QLocale, QSignalBlocker, Qt, QTranslator
from PySide6.QtWidgets import QApplication, QComboBox, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator, QWidget

from youtube_downloader.ui.catalog import ENGLISH, URL_ERRORS


_SINGULAR = {
    "Playlist · {0} öğe · {1} indirme dışı": "Playlist · {0} item · {1} unavailable",
    "Tamamlandı · {0} dosya": "Completed · {0} file",
    "{0} video": "{0} video",
    "{0} video başarıyla indirildi": "{0} video downloaded",
    "{0} video başarıyla indirildi.": "{0} video downloaded.",
    "{0} video indirme sırasına alındı": "{0} video queued",
    "{0} örnek isteği · her öğenin kalitesi indirmede belirlenir": "{0} sample request · quality is decided for each download",
    "{0} öğe iptal edildi": "{0} item canceled",
    "{0} dosya doğrulandı ve kaydedildi.": "{0} file verified and saved.",
    "İptal edilmeden önce {0} dosya tamamlandı": "{0} file completed before cancellation",
    "Önceden kaydedilen {0} dosya artık bulunamıyor veya doğrulanamıyor: {1}": "{0} previously saved file is now missing or could not be verified: {1}",
    "• … ve {0} hata daha": "• … and {0} more error",
    "… ve {0} tamamlanan öğe": "… and {0} more completed item",
}


@dataclass(frozen=True, slots=True)
class Message:
    source: str
    args: tuple = ()


@dataclass(frozen=True, slots=True)
class Joined:
    separator: str
    parts: tuple


@dataclass(frozen=True, slots=True)
class Formatted:
    value: datetime | int | float
    kind: str


def m(source: str, *args) -> Message:
    return Message(source, args)


def joined(separator: str, parts) -> Joined:
    return Joined(separator, tuple(parts))


def measure(value: datetime | int | float, kind: str) -> Formatted:
    return Formatted(value, kind)


def _format(value: Formatted, locale: QLocale) -> str:
    if value.kind == "date":
        return locale.toString(value.value, "dd.MM.yyyy HH:mm" if locale.language() == QLocale.Language.Turkish else "MMM d, yyyy HH:mm")
    if value.kind == "size":
        amount = float(value.value)
        for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
            if amount < 1024 or unit == "PiB":
                return f"{locale.toString(amount, 'f', 0 if unit == 'B' else 1)} {unit}"
            amount /= 1024
    return locale.toString(value.value)


def render(value):
    if isinstance(value, Message):
        source = value.source
        if QLocale().language() != QLocale.Language.Turkish:
            source = ENGLISH.get(source, source)
            if value.args and type(value.args[0]) is int and value.args[0] == 1:
                source = _SINGULAR.get(value.source, source)
        return source.format(*(render(argument) for argument in value.args)) if value.args else source
    if isinstance(value, Joined):
        return value.separator.join(str(render(part)) for part in value.parts if part)
    if isinstance(value, Formatted):
        return _format(value, QLocale())
    if isinstance(value, (list, tuple)):
        return [render(part) for part in value]
    return value


def tr(source: str, *args) -> str:
    return render(m(source, *args))


def set_locale(language: str) -> None:
    app = QApplication.instance()
    locale = QLocale("tr_TR" if language == "tr" else "en_US")
    QLocale.setDefault(locale)
    if getattr(app, "_desktop_language", None) == language:
        return
    old = getattr(app, "_desktop_qt_translator", None)
    if old is not None:
        app.removeTranslator(old)
    translator = QTranslator(app)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if language == "tr" and translator.load("qtbase_tr", translations):
        app.installTranslator(translator)
    app._desktop_qt_translator = translator
    app._desktop_language = language
    if old is not None:
        old.deleteLater()


_LOCALIZABLE = (Message, Joined, Formatted)
_CHOICE_TEXT = Qt.ItemDataRole.UserRole + 30
_ITEM_TEXT = Qt.ItemDataRole.UserRole + 31
_ITEM_TIP = Qt.ItemDataRole.UserRole + 32


def bind(widget, value, setter="setText"):
    bindings = getattr(widget, "_localized_text", None)
    if isinstance(value, _LOCALIZABLE) or isinstance(value, (tuple, list)):
        if bindings is None:
            bindings = widget._localized_text = {}
        bindings[setter] = value
    elif bindings is not None:
        bindings.pop(setter, None)
    getattr(widget, setter)(render(value))


def source_text(widget, setter="setText"):
    return getattr(widget, "_localized_text", {}).get(setter)


def labeled(kind, value, *args):
    widget = kind(*args)
    bind(widget, value)
    return widget


def choice(combo: QComboBox, value, data=None) -> None:
    combo.addItem(render(value), data)
    if isinstance(value, _LOCALIZABLE):
        combo.setItemData(combo.count() - 1, value, _CHOICE_TEXT)


def table_text(item, value, *, column=None, tooltip=False):
    role = _ITEM_TIP if tooltip else _ITEM_TEXT
    indices = () if column is None else (column,)
    item.setData(*indices, role, value if isinstance(value, _LOCALIZABLE) else None)
    getattr(item, "setToolTip" if tooltip else "setText")(*indices, render(value))


def table_item(value):
    item = QTableWidgetItem()
    table_text(item, value)
    return item


def tree_item(parent, values):
    item = QTreeWidgetItem(parent)
    for column, value in enumerate(values):
        table_text(item, value, column=column)
    return item


def _refresh_item(item, column=None):
    indices = () if column is None else (column,)
    for role, method in ((_ITEM_TEXT, item.setText), (_ITEM_TIP, item.setToolTip)):
        value = item.data(*indices, role)
        if value is not None:
            method(*indices, render(value))


def refresh_text(root: QWidget) -> None:
    root.setLocale(QLocale())
    for widget in (root, *root.findChildren(QWidget)):
        for setter, value in getattr(widget, "_localized_text", {}).items():
            getattr(widget, setter)(render(value))
        if isinstance(widget, QComboBox):
            with QSignalBlocker(widget):
                for row in range(widget.count()):
                    if (value := widget.itemData(row, _CHOICE_TEXT)) is not None:
                        widget.setItemText(row, render(value))
        elif isinstance(widget, QTableWidget):
            with QSignalBlocker(widget):
                for row in range(widget.rowCount()):
                    for col in range(widget.columnCount()):
                        if (item := widget.item(row, col)) is not None:
                            _refresh_item(item)
        elif isinstance(widget, QTreeWidget):
            with QSignalBlocker(widget):
                iterator = QTreeWidgetItemIterator(widget)
                while (item := iterator.value()) is not None:
                    for col in range(widget.columnCount()):
                        _refresh_item(item, col)
                    iterator += 1


@lru_cache(maxsize=1)
def _legacy_templates():
    sources = (
        "Yönetilen yt-dlp güncel ({0}).", "yt-dlp {0} kurulabilir. Etkin yönetilen sürüm: {1}.",
        "{0} öğe · {1} erişilemeyen/özel · {2} erişimi bilinmeyen. {3} öğenin formatı doğrulandı ({4} ayrıntı isteği). "
        "Kalite seçenekleri gözlenen örneklerdir. Her öğenin formatı indirmede ayrı seçilir.",
        "{0}p’ye kadar", "{0} kb/sn", "{0} sn", "{0}. playlist öğesine erişilemiyor.",
        "{0} manuel {1}", "{0} otomatik {1}", "{0} manuel · {1}", "{0} otomatik · {1}",
        "ölçülen ses bit hızı ≈{0} kb/sn", "istenen ses bit hızı {0} kb/sn", "Geçersiz kuyruk geçişi ({0} → {1}).",
    )
    return tuple((key, re.compile(re.sub(r"\\\{\d+\\\}", "(.+?)", re.escape(key)))) for key in sources)


def legacy(value: str):
    """Localize known service summaries without changing stored records or exception text."""
    if not isinstance(value, str) or not value:
        return value
    if value in ENGLISH:
        return m(value)
    if value in URL_ERRORS:
        return m(URL_ERRORS[value])
    for source, pattern in _legacy_templates():
        if match := pattern.fullmatch(value):
            arguments = tuple(m(arg) if arg in {"yok", "gömülü"} else arg for arg in match.groups())
            return m(source, *arguments)
    return value


def legacy_quality(value: str):
    if not value:
        return value
    whole = legacy(value)
    return joined(" · ", map(legacy, value.split(" · "))) if isinstance(whole, str) and " · " in value else whole


def rate_text(value: str):
    match = re.fullmatch(r"(\d+(?:[.,]\d+)?) (B|KiB|MiB|GiB|TiB)/(s|sn)", value)
    if match:
        return m("{0} {1}/sn" if match[3] == "sn" else "{0} {1}/s",
                 measure(float(match[1].replace(",", ".")), "number"), match[2])
    return value
