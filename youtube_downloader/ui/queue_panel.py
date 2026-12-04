from __future__ import annotations

from collections.abc import Callable
from math import isfinite

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHeaderView, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from youtube_downloader.core.download_queue import ACTIVE, RETRYABLE, QueueTask, TaskState
from youtube_downloader.core.errors import MEDIA_OPTION_ERRORS
from youtube_downloader.core.formats import requested_quality
from youtube_downloader.core.models import AudioFormat, MediaType, ProgressStage, QualityIntent, VideoProfile
from youtube_downloader.services.queue_manager import QueueProgress
from youtube_downloader.ui.components import (
    STATUS_TONE, TRANSFER_PERCENT, ActionLayout, TableIndicatorDelegate, action_group, page_title,
)


_LABEL = {
    TaskState.QUEUED: "Bekliyor", TaskState.ANALYZING: "Analiz ediliyor", TaskState.DOWNLOADING: "İndiriliyor",
    TaskState.PROCESSING: "İşleniyor", TaskState.PAUSED: "Duraklatıldı", TaskState.INTERRUPTED: "Kesintiye uğradı",
    TaskState.COMPLETED: "Tamamlandı", TaskState.FAILED: "Başarısız", TaskState.CANCELLED: "İptal edildi",
}
_VIDEO_PROFILE = {VideoProfile.COMPATIBLE_MP4: "MP4", VideoProfile.BEST_QUALITY: "Kaynak", VideoProfile.ORIGINAL: "Orijinal"}
_TONE = {
    TaskState.DOWNLOADING: "accent", TaskState.PROCESSING: "accent", TaskState.COMPLETED: "success",
    TaskState.FAILED: "error", TaskState.INTERRUPTED: "warning", TaskState.CANCELLED: "secondary",
}


class QueuePanel(QFrame):
    def __init__(self, dispatch: Callable):
        super().__init__()
        self.dispatch = dispatch
        self.tasks: tuple[QueueTask, ...] = ()
        self.rows = {}
        self.live_revisions = {}
        self.idle = True
        self.can_cancel = False
        self.can_add_selection = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(page_title("İndirmeler"))
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Her satıra bir YouTube video veya oynatma listesi bağlantısı")
        self.input.setAccessibleName("Kuyruğa eklenecek bağlantılar")
        self.input.setTabChangesFocus(True)
        self.input.setFixedHeight(self.input.fontMetrics().height() * 2 + 16)
        self.input.textChanged.connect(self._sync)
        layout.addWidget(self.input)

        self.tree = QTreeWidget()
        self.tree.setAccessibleName("İndirme sırası ve görev durumu")
        self.tree.setHeaderLabels(["Sıra / başlık", "Biçim / kalite", "Durum", "İlerleme"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setItemDelegate(TableIndicatorDelegate(self.tree))
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(16)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(1, 116)
        self.tree.setColumnWidth(2, 138)
        self.tree.itemSelectionChanged.connect(self._sync)

        self.buttons = {}
        for action, caption in (
            ("add", "Bağlantıları ekle"), ("selection", "Analiz seçimini ekle"),
            ("start_all", "Kuyruğu başlat"), ("start", "Seçili görevi başlat"), ("cancel", "İptal"),
            ("up", "Yukarı"), ("down", "Aşağı"), ("retry", "Yeniden dene"), ("recover", "Kurtarmayı denetle"),
            ("open", "Dosyayı aç"), ("folder", "Klasörü aç"), ("remove", "Kaydı kaldır"), ("clear", "Tamamlananları temizle"),
        ):
            button = QPushButton(caption)
            button.clicked.connect(lambda _checked=False, key=action: self._action(key))
            self.buttons[action] = button
        self.buttons["start_all"].setObjectName("Primary")
        layout.addWidget(action_group(self.buttons["add"], self.buttons["selection"]), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.tree, 1)
        QWidget.setTabOrder(self.input, self.buttons["add"])
        QWidget.setTabOrder(self.buttons["add"], self.buttons["selection"])
        QWidget.setTabOrder(self.buttons["selection"], self.tree)
        toolbar = ActionLayout()
        toolbar.setSpacing(12)
        for keys in (("start_all", "start", "cancel"), ("up", "down"), ("retry", "recover"),
                     ("open", "folder"), ("remove", "clear")):
            toolbar.addWidget(action_group(*(self.buttons[key] for key in keys)))
        layout.addLayout(toolbar)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setObjectName("Muted")
        layout.addWidget(self.message)
        self.empty = QLabel("Kuyruk boş.")
        self.empty.setObjectName("Muted")
        layout.addWidget(self.empty)
        self.buttons["retry"].setToolTip("Kısmi aktarım yalnızca aynı oturumda motor doğrularsa sürdürülebilir.")
        self._sync()

    def _selected(self):
        row = self.tree.currentItem()
        if row is None:
            return None, None
        task_id, item_id = row.data(0, Qt.ItemDataRole.UserRole)
        task = next((item for item in self.tasks if item.id == task_id), None)
        item = next((item for item in task.items if item.id == item_id), None) if task else None
        return task, item

    @staticmethod
    def _output(task, item):
        if item:
            return item.output
        return next((child.output for child in task.items if child.output), None) if task else None

    def selected_output(self):
        return self._output(*self._selected())

    def _sync(self) -> None:
        task, item = self._selected()
        pending = [value.id for value in self.tasks if value.state is TaskState.QUEUED]
        position = pending.index(task.id) if task and task.id in pending else None
        states = {
            "add": bool(self.input.toPlainText().strip()), "selection": self.can_add_selection,
            "start": position is not None, "start_all": bool(pending), "up": position is not None and position > 0,
            "down": position is not None and position < len(pending) - 1,
            "retry": bool(task and task.state in RETRYABLE and not task.uncertain),
            "recover": True, "remove": bool(task and task.state not in ACTIVE),
            "clear": any(value.state is TaskState.COMPLETED for value in self.tasks),
            "open": self._output(task, item) is not None, "folder": self._output(task, item) is not None,
            "cancel": position is not None,
        }
        self.input.setEnabled(self.idle)
        for key, allowed in states.items():
            self.buttons[key].setEnabled((self.idle and allowed) or (key == "cancel" and self.can_cancel))

    def set_admission(self, idle: bool, *, cancel: bool, selection: bool) -> None:
        self.idle, self.can_cancel, self.can_add_selection = idle, cancel, selection
        self._sync()

    def update_tasks(self, tasks: tuple[QueueTask, ...]) -> None:
        selected, selected_item = self._selected()
        expanded = {task_id for task_id, row in self.rows.items() if row.isExpanded()}
        self.tasks, self.rows, self.live_revisions = tasks, {}, {}
        self.tree.clear()
        self.empty.setVisible(not tasks)
        for order, task in enumerate(tasks, 1):
            request = task.request
            if request.media_type is MediaType.AUDIO:
                policy = "Kaynak ses" if request.audio_format is AudioFormat.BEST else request.audio_format.value.upper()
                if request.options.bitrate_kbps is not None:
                    policy += f" · {request.options.bitrate_kbps} kb/sn"
            else:
                quality = requested_quality(request)
                label = f"≤{quality.height}p" if quality.intent is QualityIntent.MAXIMUM and quality.height else quality.label
                policy = f"{_VIDEO_PROFILE[request.video_profile]} · {label}"
            summary = f"{sum(item.output is not None for item in task.items)}/{len(task.items)}" if task.items else ""
            state = _LABEL[task.state] + (" · çıktı belirsiz" if task.uncertain and task.state is TaskState.INTERRUPTED else "")
            row = QTreeWidgetItem(self.tree, [f"{order}. {task.title}", policy, state, summary])
            row.setData(0, Qt.ItemDataRole.UserRole, (task.id, None))
            row.setData(2, STATUS_TONE, _TONE.get(task.state))
            row.setToolTip(0, f"{task.title}\n{task.request.url}")
            row.setToolTip(1, policy)
            row.setToolTip(2, state)
            if task.error:
                row.setToolTip(2, f"{state}\n{MEDIA_OPTION_ERRORS.get(task.error, task.error)}")
            self.rows[task.id] = row
            self.live_revisions[task.id] = task.revision
            if selected and selected.id == task.id:
                self.tree.setCurrentItem(row)
            for item in task.items:
                child = QTreeWidgetItem(row, [f"{item.entry.position}. {item.entry.title}", "", _LABEL[item.state], ""])
                child.setData(0, Qt.ItemDataRole.UserRole, (task.id, item.id))
                child.setData(2, STATUS_TONE, _TONE.get(item.state))
                if item.error:
                    child.setToolTip(2, MEDIA_OPTION_ERRORS.get(item.error, item.error))
                child.setToolTip(0, "\n".join(filter(None, (item.entry.title, str(item.output) if item.output else ""))))
                if selected_item and selected_item.id == item.id:
                    self.tree.setCurrentItem(child)
            row.setExpanded(task.id in expanded or bool(selected_item and selected_item in task.items))
        self._sync()

    def update_progress(self, event: QueueProgress) -> None:
        row = self.rows.get(event.task_id)
        if row is None or event.revision < self.live_revisions[event.task_id]:
            return
        self.live_revisions[event.task_id] = event.revision
        row.setText(2, _LABEL[event.state])
        row.setData(2, STATUS_TONE, _TONE.get(event.state))
        row.setToolTip(2, _LABEL[event.state])
        row.setData(3, TRANSFER_PERCENT, None)
        if event.progress:
            progress = event.progress
            estimate = "≈" if progress.total_is_estimate else ""
            percent = progress.percent
            fraction = ""
            if percent is not None and isfinite(percent):
                percent = max(0, min(100, percent))
                fraction = f"{estimate}%{percent:.0f}"
                if event.state is TaskState.DOWNLOADING and progress.stage in {None, ProgressStage.DOWNLOADING}:
                    row.setData(3, TRANSFER_PERCENT, percent)
            stream = f"{progress.stream_index}/{progress.stream_count} akış" if progress.stream_index and progress.stream_count else ""
            metrics = " · ".join(filter(None, (fraction, progress.speed, progress.eta)))
            row.setText(3, metrics or progress.status)
            row.setToolTip(3, "\n".join(filter(None, (progress.status, stream, metrics))))
        else:
            row.setText(3, "")
            row.setToolTip(3, "")

    def _action(self, action: str) -> None:
        if not self.buttons[action].isEnabled():
            return
        task, _ = self._selected()
        if action in {"remove", "clear"}:
            if action == "clear":
                message = "Tamamlanan görev kayıtları temizlensin mi? Dosyalar korunur."
            elif task.uncertain:
                message = "Doğrulanmamış çıktı kaydı kaldırılsın mı? Dosyalar korunur."
            else:
                message = "Seçili görev kaydı kaldırılsın mı? Dosyalar korunur."
            reply = QMessageBox.question(
                self, "İndirme kuyruğu", message, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self.dispatch(action, task.id if task else None)
