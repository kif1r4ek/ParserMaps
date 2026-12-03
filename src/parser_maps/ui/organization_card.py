"""Карточка организации с контактами для экранов «Результаты» и «Гибрид»."""

from __future__ import annotations

import re
from html import escape
from pathlib import Path
from urllib.parse import quote, unquote

from PySide6.QtCore import QRectF, Qt, QUrl, QUrlQuery
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QImage, QMouseEvent, QPainter, QTextDocument
from PySide6.QtWidgets import QApplication, QTextBrowser, QToolTip

from parser_maps.core.models import Contact, Organization
from parser_maps.export.columns import COLUMN_BY_KEY

_SOCIAL_NAMES = {
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "vk": "ВКонтакте",
    "vkontakte": "ВКонтакте",
    "instagram": "Instagram",
    "facebook": "Facebook",
    "ok": "Одноклассники",
    "odnoklassniki": "Одноклассники",
    "youtube": "YouTube",
    "tiktok": "TikTok",
}
_SOCIAL_DOMAINS = {
    "wa.me": "whatsapp", "whatsapp.com": "whatsapp", "t.me": "telegram", "telegram.me": "telegram",
    "vk.com": "vk", "vk.ru": "vk", "instagram.com": "instagram", "facebook.com": "facebook",
    "ok.ru": "ok", "youtube.com": "youtube", "tiktok.com": "tiktok",
}


class OrganizationCard(QTextBrowser):
    def __init__(self, *, show_source: bool = True) -> None:
        super().__init__()
        self._show_source = show_source
        self._copy_image = _copy_icon()
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._contact_action)

    def set_organization(self, org: Organization | None) -> None:
        if org is None:
            self.clear()
            return
        # clear() при обновлении модели удаляет ресурсы документа вместе с текстом.
        self.document().addResource(
            QTextDocument.ResourceType.ImageResource, QUrl("copy-icon"), self._copy_image
        )
        self.setHtml(_org_html(org, show_source=self._show_source))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        copy_clicked = (
            event.button() == Qt.MouseButton.LeftButton
            and self.anchorAt(event.position().toPoint()).startswith("parsermaps-copy:")
        )
        super().mouseReleaseEvent(event)
        if copy_clicked and self.hasFocus():
            self.clearFocus()

    def _contact_action(self, target: QUrl) -> None:
        if target.scheme() == "parsermaps-copy":
            QApplication.clipboard().setText(target.path(QUrl.ComponentFormattingOption.FullyDecoded))
            QToolTip.showText(QCursor.pos(), "Скопировано", self)
        elif target.isValid() and (
            target.scheme() == "mailto" or (target.scheme() in {"http", "https"} and target.host())
        ):
            QDesktopServices.openUrl(target)


def _copy_icon() -> QImage:
    source = QImage(str(Path(__file__).parent / "assets" / "copy.png"))
    glyph = source.scaled(
        28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    glyph = glyph.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    with QPainter(glyph) as painter:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(glyph.rect(), QColor("#697FDB"))

    icon = QImage(40, 40, QImage.Format.Format_ARGB32_Premultiplied)
    icon.fill(Qt.GlobalColor.transparent)
    with QPainter(icon) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(105, 127, 219, 28))
        painter.drawRoundedRect(QRectF(0, 0, 40, 40), 10, 10)
        painter.drawImage(6, 6, glyph)
    return icon


def _web_url(value: str) -> str | None:
    value = value.strip()
    if value.startswith("//"):
        value = "https:" + value
    elif re.match(r"^[^:/?#@\s]+\.[^:/?#@\s]+(?::[0-9]+)?(?:[/?#]|$)", value):
        value = "https://" + value
    url = QUrl(value, QUrl.ParsingMode.StrictMode)
    if url.isValid() and url.scheme() in {"http", "https"} and url.host():
        return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
    return None


def _social_url(contact: Contact) -> str | None:
    value = contact.value.strip()
    url = QUrl(value)
    if url.scheme() == "whatsapp" and url.host() == "send":
        query = QUrlQuery(url)
        phone = unquote(query.queryItemValue("phone", QUrl.ComponentFormattingOption.FullyEncoded))
        query.removeAllQueryItems("phone")
    elif (contact.label or "").casefold() == "whatsapp":
        phone = value
        query = QUrlQuery()
    else:
        return _web_url(value)

    digits = re.sub(r"[+() .-]", "", phone)
    if re.fullmatch(r"[1-9][0-9]{6,14}", digits):
        chat = QUrl(f"https://wa.me/{digits}")
        if not query.isEmpty():
            chat.setQuery(query)
        return chat.toString(QUrl.ComponentFormattingOption.FullyEncoded)
    return _web_url(value)


def _short_label(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _site_label(url: str) -> str:
    address = QUrl(url)
    host = address.authority().rsplit("@", 1)[-1].removeprefix("www.")
    first_segment, separator, _ = address.path().strip("/").partition("/")
    if not first_segment:
        return host
    path = "/" + first_segment + ("/…" if separator else "")
    return host + _short_label(path, max(4, 28 - len(host)))


def _social_label(contact: Contact, href: str | None) -> str:
    address = QUrl(href or "")
    host = address.host()
    domain = ".".join(host.split(".")[-2:])
    network = _SOCIAL_DOMAINS.get(domain, (contact.label or "").casefold())
    name = _SOCIAL_NAMES.get(network, contact.label or host or "Соцсеть")
    profile = address.path().strip("/").partition("/")[0]
    if network == "whatsapp":
        phone = unquote(QUrlQuery(address).queryItemValue("phone")) or profile
        profile = "+" + phone.lstrip("+") if re.fullmatch(r"\+?[1-9][0-9]{6,14}", phone) else "Написать"
    elif domain in _SOCIAL_DOMAINS:
        if profile in {"_u", "s", "channel", "user", "c", "profile", "groups"}:
            profile = address.path().strip("/").split("/", 1)[-1].partition("/")[0]
        if profile == "profile.php":
            profile = QUrlQuery(address).queryItemValue("id")
        elif (network == "instagram" and profile in {"p", "reel", "reels", "stories"}) or (
            network == "youtube" and profile in {"watch", "shorts"}
        ):
            profile = "Открыть публикацию"
        elif network == "telegram" and (profile == "joinchat" or profile.startswith("+")):
            profile = "Открыть приглашение"
        elif profile and network in {"telegram", "instagram"} and not profile.startswith("@"):
            profile = "@" + profile
    else:
        # В ссылках через редирект путь может содержать служебный идентификатор.
        profile = contact.value if not href else ""
    return f"{name} · {_short_label(profile, 26)}" if profile else name


def _org_html(o: Organization, *, show_source: bool) -> str:
    """HTML панели деталей. Все значения из карт экранируются (в названиях бывают <, &, кавычки)."""

    def e(text: str | None) -> str:
        return escape(text or "", quote=True)

    def line(label: str, value_html: str) -> str:
        return f"<p style='margin:4px 0'><b>{label}:</b> {value_html}</p>" if value_html else ""

    def link(url: str | None, text: str, title: str = "") -> str:
        if not url:
            return e(text)
        return f'<a href="{e(url)}" style="color:#6377C6" title="{e(title)}">{e(text)}</a>'

    def copy_icon(value: str, title: str) -> str:
        copy_url = "parsermaps-copy:" + quote(value, safe="")
        return (
            f'&nbsp;<a href="{copy_url}" title="{title}">'
            f'<img src="copy-icon" width="20" height="20" style="vertical-align:middle" alt="{title}"></a>'
        )

    def site_row(value: str) -> str:
        url = _web_url(value)
        label = _site_label(url) if url else _short_label(value, 34)
        return link(url, label, value) + copy_icon(value, "Скопировать сайт")

    def email_row(value: str) -> str:
        address = value.strip()
        url = None
        if re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+", address):
            url = "mailto:" + quote(address, safe="@+")
        return link(url, address, "Написать письмо") + copy_icon(address, "Скопировать почту")

    def social_row(contact: Contact) -> str:
        url = _social_url(contact)
        return link(url, _social_label(contact, url), contact.value)

    phones = "<br>".join(e(p.value) for p in o.phones)
    sites = "<br>".join(site_row(w.value) for w in o.websites)
    socials = "<br>".join(social_row(s) for s in o.socials)
    emails = "<br>".join(email_row(m.value) for m in o.emails)
    coordinates = (
        f"{o.lat:.6f}, {o.lon:.6f}" if o.lat is not None and o.lon is not None else ""
    )
    return (
        f"<h3 style='margin:0 0 8px 0'>{e(o.name)}</h3>"
        + (line("Источник", e(str(o.source))) if show_source else "")
        + line("Адрес", e(o.address))
        + line("Телефоны", phones)
        + line("Сайт", sites)
        + line("Email", emails)
        + line("Соцсети", socials)
        + line("Рубрики", e(", ".join(o.rubrics)))
        + line("Часы работы", e(COLUMN_BY_KEY["hours"].value(o)))
        + line("Филиалов", e(COLUMN_BY_KEY["branch_count"].value(o)))
        + line("Координаты", coordinates)
        + line("Описание", e(o.description))
        + f"<p style='margin:8px 0'>{link(_web_url(o.card_url), 'Открыть карточку →')}</p>"
    )
