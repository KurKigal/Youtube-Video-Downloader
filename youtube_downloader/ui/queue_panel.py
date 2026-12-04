from __future__ import annotations

from collections.abc import Callable
from math import isfinite

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout,
)

from youtube_downloader.core.download_queue import ACTIVE, RETRYABLE, QueueTask, TaskState
from youtube_downloader.core.errors import MEDIA_OPTION_ERRORS
from youtube_downloader.core.formats import requested_quality
from youtube_downloader.core.models import MediaType
from youtube_downloader.services.queue_manager import QueueProgress


_LABEL = {
    TaskState.QUEUED: "Bekliyor", TaskState.ANALYZING: "Analiz ediliyor", TaskState.DOWNLOADING: "İndiriliyor",
    TaskState.PROCESSING: "İşleniyor", TaskState.PAUSED: "Duraklatıldı", TaskState.INTERRUPTED: "Kesintiye uğradı",
    TaskState.COMPLETED: "Tamamlandı", TaskState.FAILED: "Başarısız", TaskState.CANCELLED: "İptal edildi",
}


class QueuePanel(QFrame):
    def __init__(self, dispatch: Callable):
        super().__init__()
        self.setObjectName("Card")
        self.dispatch = dispatch
        self.tasks: tuple[QueueTask, ...] = ()
        self.rows = {}
        self.live_revisions = {}
        self.idle = True
        self.can_cancel = False
        self.can_add_selection = False

        layout = QVBoxLayout(self)
        title = QLabel("İndirme kuyruğu")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Her satıra bir YouTube video veya oynatma listesi bağlantısı")
        self.input.setMaximumHeight(80)
        self.input.textChanged.connect(self._sync)
        layout.addWidget(self.input)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Başlık", "Biçim / kalite", "Durum", "İlerleme"])
        self.tree.setColumnWidth(0, 265)
        self.tree.setColumnWidth(1, 180)
        self.tree.setColumnWidth(2, 135)
        self.tree.itemSelectionChanged.connect(self._sync)
        layout.addWidget(self.tree)

        self.buttons = {}
        for group in (
            (("add", "Bağlantıları ekle"), ("selection", "Analiz seçimini ekle"),
             ("start", "Seçili görevi başlat"), ("start_all", "Kuyruğu başlat"), ("cancel", "İptal")),
            (("up", "Yukarı"), ("down", "Aşağı"), ("retry", "Yeniden denemeye al"),
             ("recover", "Yenile / kurtarmayı denetle"), ("remove", "Kaydı kaldır")),
            (("open", "Dosyayı aç"), ("folder", "Klasörü aç"), ("clear", "Tamamlanan kayıtları temizle")),
        ):
            line = QHBoxLayout()
            for action, caption in group:
                button = QPushButton(caption)
                button.setObjectName("Ghost")
                button.clicked.connect(lambda _checked=False, key=action: self._action(key))
                self.buttons[action] = button
                line.addWidget(button)
            line.addStretch(1)
            layout.addLayout(line)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setObjectName("Muted")
        layout.addWidget(self.message)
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
        for task in tasks:
            request = task.request
            policy = (request.audio_format.value.upper() if request.media_type is MediaType.AUDIO else
                      f"{request.video_profile.value.replace('_', ' ')} · {requested_quality(request).label}")
            summary = f"{sum(item.output is not None for item in task.items)}/{len(task.items)}" if task.items else ""
            state = _LABEL[task.state] + (" · çıktı belirsiz" if task.uncertain and task.state is TaskState.INTERRUPTED else "")
            row = QTreeWidgetItem(self.tree, [task.title, policy, state, summary])
            row.setData(0, Qt.ItemDataRole.UserRole, (task.id, None))
            row.setToolTip(0, task.request.url)
            if task.error:
                row.setToolTip(2, MEDIA_OPTION_ERRORS.get(task.error, task.error))
            self.rows[task.id] = row
            self.live_revisions[task.id] = task.revision
            if selected and selected.id == task.id:
                self.tree.setCurrentItem(row)
            for item in task.items:
                child = QTreeWidgetItem(row, [f"{item.entry.position}. {item.entry.title}", "", _LABEL[item.state], ""])
                child.setData(0, Qt.ItemDataRole.UserRole, (task.id, item.id))
                if item.error:
                    child.setToolTip(2, MEDIA_OPTION_ERRORS.get(item.error, item.error))
                if item.output:
                    child.setToolTip(0, str(item.output))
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
        if event.progress:
            progress = event.progress
            estimate = "≈" if progress.total_is_estimate else ""
            fraction = f"{estimate}%{progress.percent:.0f}" if progress.percent is not None and isfinite(progress.percent) else ""
            stream = f"{progress.stream_index}/{progress.stream_count} akış" if progress.stream_index and progress.stream_count else ""
            metrics = [stream, fraction, progress.speed,
                       f"Kalan {progress.eta}" if progress.eta else ""]
            row.setText(3, " · ".join(part for part in metrics if part) or progress.status)
        else:
            row.setText(3, "")

    def _action(self, action: str) -> None:
        if not self.buttons[action].isEnabled():
            return
        task, item = self._selected()
        if action in {"open", "folder"}:
            output = self._output(task, item)
            path = output.parent if action == "folder" else output
            if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                self.message.setText("Dosya veya klasör açılamadı. Çıktı taşınmış olabilir.")
            return
        if action == "remove" and task.uncertain:
            reply = QMessageBox.question(self, "Kurtarma kaydı",
                                         "Bu işlem doğrulanmamış çıktı kaydını kaldırır. Dosyalar korunur. Devam edilsin mi?")
            if reply != QMessageBox.StandardButton.Yes:
                return
        self.dispatch(action, task.id if task else None)
