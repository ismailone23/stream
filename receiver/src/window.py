import math

from PySide6 import QtCore, QtGui, QtWidgets


class CameraDashboard(QtWidgets.QWidget):
    # Emitted from network threads; Qt queues them onto the GUI thread.
    frame_ready = QtCore.Signal(int, QtGui.QImage)
    status = QtCore.Signal(int, str)
    stats = QtCore.Signal(int, str)

    def __init__(self, cameras, profiles):
        super().__init__()
        self.names = [cam["name"] for cam in cameras]
        # Read by network threads; replacing a list item is atomic in CPython.
        self.selected = [cam["profile"] for cam in cameras]
        self.boxes, self.views = [], []
        layout = QtWidgets.QGridLayout(self)
        cols = math.ceil(math.sqrt(len(cameras)))
        for i, cam in enumerate(cameras):
            box = QtWidgets.QGroupBox(cam["name"])
            quality = QtWidgets.QComboBox()
            quality.addItems(profiles)
            quality.setCurrentText(cam["profile"])
            quality.currentTextChanged.connect(lambda text, i=i: self.selected.__setitem__(i, text))
            view = QtWidgets.QLabel("Connecting…", alignment=QtCore.Qt.AlignCenter)
            # Ignored policy stops the label growing to fit each new pixmap.
            view.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
            box_layout = QtWidgets.QVBoxLayout(box)
            box_layout.addWidget(quality)
            box_layout.addWidget(view)
            layout.addWidget(box, i // cols, i % cols)
            self.boxes.append(box)
            self.views.append(view)

        self.frame_ready.connect(self.show_frame)
        self.status.connect(lambda i, text: self.views[i].setText(text))
        self.stats.connect(lambda i, text: self.boxes[i].setTitle(f"{self.names[i]}  —  {text}"))

    @QtCore.Slot(int, QtGui.QImage)
    def show_frame(self, i, image):
        view = self.views[i]
        view.setPixmap(
            QtGui.QPixmap.fromImage(image).scaled(
                view.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation
            )
        )
