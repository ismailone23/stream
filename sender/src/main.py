import cv2
import socket
import pickle
import struct

server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server_socket.bind(("192.168.0.139", 8888))
server_socket.listen(5)

print("listening on 192.168.0.139:8888")

client_socket, client_address = server_socket.accept()
print(f"Connection from {client_address} accepted.")

cap = cv2.VideoCapture(0)
while True:
    ret, frame = cap.read()
    frame_data = pickle.dumps(frame)
    client_socket.sendall(struct.pack("Q", len(frame_data)))
    client_socket.sendall(frame_data)

    if cv2.waitKey(1) == 13:
        break
cap.release()
cap.destroyAllWindows()
