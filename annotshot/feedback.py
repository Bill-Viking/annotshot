"""The local feedback box and the public repository's issue forms."""
import platform
from urllib.parse import quote, urlencode

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QVBoxLayout)

from . import __version__

CHOOSER_URL = "https://github.com/Bill-Viking/annotshot/issues/new/choose"
EMAIL = "annotshot.feedback@gmail.com"
TIP = ("Report a bug or suggest an improvement: shows our address and the "
       "version details")


def details_text() -> str:
    """Only the program version and the system's public version details."""
    system = platform.system()
    if system == "Windows":
        line = f"Windows {platform.release()} ({platform.version()})"
    elif system == "Darwin":
        line = f"macOS {platform.mac_ver()[0]}"
    else:
        line = f"{system} {platform.release()}"
    return f"Annotshot {__version__}\n{line}"


def mailto_url() -> str:
    """A draft the person reads and sends in their own mail program."""
    subject = quote(f"Annotshot {__version__} feedback", safe="")
    body = quote(("\n\n---\n" + details_text()).replace("\n", "\r\n"), safe="")
    return f"mailto:{EMAIL}?subject={subject}&body={body}"


class FeedbackBox(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Send feedback")
        self.setAttribute(Qt.WA_DeleteOnClose)
        box = QVBoxLayout(self)
        box.setSpacing(8)
        intro = QLabel("Tell us what went wrong or what you would like.", self)
        intro.setWordWrap(True)
        box.addWidget(intro)
        box.addWidget(QLabel("Write to us at", self))
        self.address = QLabel(EMAIL, self)
        self.address.setTextFormat(Qt.PlainText)
        self.address.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.address.setFocusPolicy(Qt.NoFocus)
        box.addWidget(self.address)
        self.write_email = QPushButton("Write an email", self)
        self.copy_address = QPushButton("Copy address", self)
        row = QHBoxLayout()
        row.addWidget(self.write_email)
        row.addWidget(self.copy_address)
        row.addStretch(1)
        box.addLayout(row)
        self.details = QPlainTextEdit(details_text(), self)
        self.details.setReadOnly(True)
        self.details.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.details.setFocusPolicy(Qt.NoFocus)
        self.details.setFixedHeight(self.details.fontMetrics().lineSpacing() * 2 + 16)
        box.addWidget(self.details)
        self.copy_details = QPushButton("Copy details", self)
        box.addWidget(self.copy_details, alignment=Qt.AlignLeft)
        self.status = QLabel("", self)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.close_button = QPushButton("Close", self)
        box.addWidget(self.close_button, alignment=Qt.AlignRight)
        for button in (self.write_email, self.copy_address,
                       self.copy_details, self.close_button):
            button.setAutoDefault(False)
        self.write_email.setDefault(True)
        self.write_email.clicked.connect(self._write_email)
        self.copy_address.clicked.connect(self._copy_address)
        self.copy_details.clicked.connect(self._copy_details)
        self.close_button.clicked.connect(self.reject)
        for first, second in zip(
                (self.write_email, self.copy_address, self.copy_details),
                (self.copy_address, self.copy_details, self.close_button)):
            self.setTabOrder(first, second)
        self.write_email.setFocus()
        self.resize(480, self.sizeHint().height())

    def _write_email(self):
        from . import help
        # ASSUMES: the system has a mail handler. False means copy the address.
        if not help.open_url(mailto_url()):
            QApplication.clipboard().setText(EMAIL)
            self.status.setText("No mail program answered. The address is copied: "
                                "paste it into your mail.")
        else:
            self.status.setText("Asked your mail program to open. If nothing opened, "
                                "use Copy address.")

    def _copy_address(self):
        QApplication.clipboard().setText(EMAIL)
        self.status.setText("Address copied")

    def _copy_details(self):
        QApplication.clipboard().setText(self.details.toPlainText())
        self.status.setText("Details copied")


def bug_url() -> str:
    """A bug form with the app version and operating system filled in."""
    query = urlencode({"template": "bug.yml", "version": __version__,
                       "os": f"{platform.system()} {platform.release()}"})
    return CHOOSER_URL.removesuffix("/choose") + "?" + query
