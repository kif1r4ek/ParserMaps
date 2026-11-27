"""Экран «Результаты»: фильтры-чипы, виртуальная таблица, панель деталей, экспорт."""

from __future__ import annotations

import re
from html import escape
from pathlib import Path
from urllib.parse import quote, unquote

from PySide6.QtCore import QItemSelection, QRectF, Qt, QUrl, QUrlQuery, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QImage, QMouseEvent, QPainter, QTextDocument
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView,
    QTextBrowser,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from parser_maps.core.models import Contact, Organization
from parser_maps.export.exporter import export_csv, export_xlsx
from parser_maps.ui.filters import ResultFilter
from parser_maps.ui.job_controls import JobControls
from parser_maps.ui.table_model import OrganizationsModel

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


class _ContactBrowser(QTextBrowser):
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        copy_clicked = (
            event.button() == Qt.MouseButton.LeftButton
            and self.anchorAt(event.position().toPoint()).startswith("parsermaps-copy:")
        )
        super().mouseReleaseEvent(event)
        if copy_clicked and self.hasFocus():
            self.clearFocus()


class ResultsScreen(QWidget):
    rowsVisible = Signal(list)  # source_id видимых строк — для приоритета P1
    pauseRequested = Signal()
    stopRequested = Signal()

    def __init__(self, model: OrganizationsModel) -> None:
        super().__init__()
        self.model = model

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Результаты")
        title.setObjectName("H1")
        header.addWidget(title)
        header.addSpacing(16)
        # Управление идущей задачей прямо здесь: после «Запустить» приложение открывает этот экран.
        self.controls = JobControls(hide_when_idle=True)
        self.controls.pauseClicked.connect(self.pauseRequested)
        self.controls.stopClicked.connect(self.stopRequested)
        header.addWidget(self.controls, 1)
        header.addSpacing(16)
        self.count = QLabel("0")
        self.count.setObjectName("Muted")
        header.addWidget(self.count)
        root.addLayout(header)

        # фильтры
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию и адресу…")
        self.search.textChanged.connect(self._apply)
        filters.addWidget(self.search, 2)
        self.chip_no_site = self._chip("Без сайта")
        self.chip_phone = self._chip("С телефоном")
        self.chip_dedup = self._chip("Без дублей")
        for chip in (self.chip_no_site, self.chip_phone, self.chip_dedup):
            chip.toggled.connect(self._apply)
            filters.addWidget(chip)
        filters.addStretch()
        self.btn_xlsx = QPushButton("Экспорт XLSX")
        self.btn_csv = QPushButton("Экспорт CSV")
        self.btn_xlsx.clicked.connect(lambda: self._export("xlsx"))
        self.btn_csv.clicked.connect(lambda: self._export("csv"))
        filters.addWidget(self.btn_xlsx)
        filters.addWidget(self.btn_csv)
        root.addLayout(filters)

        # таблица + детали
        body = QHBoxLayout()
        self.table = QTableView()
        self.table.setModel(model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(False)
        widths = (220, 100, 190, 220, 160, 100, 180, 160, 160, 240, 180, 180, 100, 100, 100)
        for i, width in enumerate(widths):
            self.table.setColumnWidth(i, width)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.selectionModel().selectionChanged.connect(self._on_select)
        body.addWidget(self.table, 3)

        self.detail = _ContactBrowser()
        self.detail.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(self._contact_action)
        self._copy_image = _copy_icon()
        self.detail.setMaximumWidth(360)
        self.detail.setPlaceholderText("Выберите организацию")
        body.addWidget(self.detail, 1)
        root.addLayout(body)

        model.modelReset.connect(self._update_count)
        model.modelReset.connect(self.detail.clear)
        self._update_count()

    def _chip(self, text: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("Chip")
        b.setText(text)
        b.setCheckable(True)
        return b

    def _apply(self) -> None:
        flt = ResultFilter(
            text=self.search.text(),
            only_without_site=self.chip_no_site.isChecked(),
            only_with_phone=self.chip_phone.isChecked(),
            dedup=self.chip_dedup.isChecked(),
        )
        self.model.set_filter(flt)

    def _update_count(self) -> None:
        self.count.setText(f"{self.model.rowCount()} из {len(self.model.all_orgs())}")

    def _on_select(self, selected: QItemSelection, _deselected: QItemSelection) -> None:
        rows = {i.row() for i in self.table.selectionModel().selectedRows()}
        if not rows:
            return
        org = self.model.org_at(next(iter(rows)))
        if org:
            # clear() при обновлении модели удаляет ресурсы документа вместе с текстом.
            self.detail.document().addResource(
                QTextDocument.ResourceType.ImageResource, QUrl("copy-icon"), self._copy_image
            )
            self.detail.setHtml(_org_html(org))
            self.rowsVisible.emit([org.source_id])

    def _contact_action(self, target: QUrl) -> None:
        if target.scheme() == "parsermaps-copy":
            QApplication.clipboard().setText(target.path(QUrl.ComponentFormattingOption.FullyDecoded))
            QToolTip.showText(QCursor.pos(), "Скопировано", self.detail)
        elif target.isValid() and (
            target.scheme() == "mailto" or (target.scheme() in {"http", "https"} and target.host())
        ):
            QDesktopServices.openUrl(target)

    def _export(self, fmt: str) -> None:
        orgs = self.model.view_orgs()
        if not orgs:
            QMessageBox.information(self, "Экспорт", "Нет данных для экспорта")
            return
        ext = "xlsx" if fmt == "xlsx" else "csv"
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить", f"organizations.{ext}", f"*.{ext}")
        if not path:
            return
        try:
            if fmt == "xlsx":
                export_xlsx(orgs, Path(path))
            else:
                export_csv(orgs, Path(path))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(self, "Экспорт", f"Сохранено: {len(orgs)} строк\n{path}")


def _copy_icon() -> QImage:
    source = QImage(str(Path(__file__).parents[1] / "assets" / "copy.png"))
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


def _org_html(o: Organization) -> str:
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
    return (
        f"<h3 style='margin:0 0 8px 0'>{e(o.name)}</h3>"
        + line("Источник", e(str(o.source)))
        + line("Адрес", e(o.address))
        + line("Телефоны", phones)
        + line("Сайт", sites)
        + line("Email", emails)
        + line("Соцсети", socials)
        + line("Рубрики", e(", ".join(o.rubrics)))
        + line("Описание", e(o.description))
        + f"<p style='margin:8px 0'>{link(_web_url(o.card_url), 'Открыть карточку →')}</p>"
    )
