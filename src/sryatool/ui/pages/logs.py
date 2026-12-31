"""Live log page + real Verification Audit Reports viewer (operations.jsonl)."""

from datetime import datetime

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sryatool.ui.save import save_text_as
from sryatool.ui.strings import is_rtl, tr


class LogsPage(QWidget):
    """Show every line sent through the log bus plus persisted verified operation audit reports."""

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        # Text to save for support; by default just what this page shows.
        self.make_report = lambda: self.view.toPlainText()

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)  # bounds memory in long sessions

        audit_header = QHBoxLayout()
        audit_title = QLabel(tr("audit_reports_title"))
        audit_title.setObjectName("SectionSubTitle")
        self.refresh_reports_button = QPushButton(tr("refresh_reports"))
        self.refresh_reports_button.clicked.connect(self.refresh_audit_reports)
        audit_header.addWidget(audit_title)
        audit_header.addStretch()
        audit_header.addWidget(self.refresh_reports_button)

        self.audit_table = QTableWidget(0, 6)
        self.audit_table.setHorizontalHeaderLabels([
            tr("audit_col_job"),
            tr("audit_col_op"),
            tr("audit_col_platform"),
            tr("audit_col_status"),
            tr("audit_col_duration"),
            tr("audit_col_evidence"),
        ])
        self.audit_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.audit_table.verticalHeader().hide()
        self.audit_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.audit_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.audit_table.setMinimumHeight(115)

        self.save_button = QPushButton(tr("save_support"))
        self.save_button.clicked.connect(self._save)
        hint = QLabel(tr("support_hint"))
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        title = QLabel(tr("logs"))
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        layout.addWidget(self.view, 2)
        layout.addLayout(audit_header)
        layout.addWidget(self.audit_table, 1)
        layout.addWidget(hint)
        layout.addWidget(self.save_button)

        # A Qt slot, so lines logged from worker threads are queued to the UI thread.
        logbus.message.connect(self.view.appendPlainText)
        self.refresh_audit_reports()

    def refresh_audit_reports(self) -> None:
        """Reload recent VerificationReport entries from ``engines.report_store``."""
        store = getattr(self.engines, "report_store", None)
        records = list(reversed(store.recent(40))) if store is not None else []
        self.audit_table.setRowCount(len(records))
        ar = is_rtl()
        for row, rec in enumerate(records):
            ok = bool(rec.get("ok"))
            verified = bool(rec.get("verified"))
            if ok and verified:
                status = "✔ مُتحقَّق" if ar else "✔ Verified"
            elif ok:
                status = "⚠ بدون تحقق" if ar else "⚠ Unverified"
            else:
                status = "✖ فشل" if ar else "✖ Failed"
            evidence = rec.get("verification_evidence") or rec.get("error") or "—"
            duration = f"{float(rec.get('duration_s') or 0.0):.2f}s"
            vals = (
                str(rec.get("job_id") or "—"),
                str(rec.get("operation") or "—"),
                str(rec.get("platform") or "—").upper(),
                status,
                duration,
                str(evidence),
            )
            for col, val in enumerate(vals):
                self.audit_table.setItem(row, col, QTableWidgetItem(val))

    def _save(self) -> None:
        name = f"Syriatool-support-{datetime.now():%Y%m%d-%H%M}.txt"
        save_text_as(self, tr("save_support"), name, self.make_report(),
                     self.logbus.log)
