import sys
import cv2
import socket
import pickle
import struct
from PySide6 import QtWidgets
from window import CameraDashboard
# client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
# client_socket.connect(("192.168.0.139", 8888))

# data = b""
# payload_size = struct.calcsize("Q")

# while True:
#     while len(data) < payload_size:
#         packet = client_socket.recv(4 * 1024)
#         if not packet:
#             break
#         data += packet

#         if not data:
#             break

#         packed_msg_size = data[:payload_size]
#         data = data[payload_size:]
#         msg_size = struct.unpack("Q", packed_msg_size)[0]

#         while len(data) < msg_size:
#             data += client_socket.recv(4 * 1024)

#         frame_data = data[:msg_size]
#         data = data[msg_size:]
#         frame = pickle.loads(frame_data)
#         cv2.imshow("Client",frame)

#         if cv2.waitKey(1) == 13:
#             break
#     cv2.destroyAllWindows() 

if __name__ == "__main__":
    app = QtWidgets.QApplication([])

    widget = CameraDashboard()
    widget.resize(800,600)

    widget.show()

    sys.exit(app.exec())