import socket
import json

HOST = "0.0.0.0"
PORT = 7878

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((HOST, PORT))

print(f"[SEVER STARTED] Listening on UDP port {PORT}...")

players = {} 

while True:
	try:
		data, addr = sock.recvfrom(2048)
		message =json.loads(data.decode("utf-8"))
		msg_type = message.get("type")

		if msg_type == "join":
			if addr not in players:
				if len(players)==0:
					players[addr] = "white"
					role = "white"
				elif len(players) == 1:
					players[addr] = "black"
					role = "black"
				else:
					role = "spectator"

				print(f"[CONNECTED] {addr} assigned role: {role}")
				response = json.dumps({"type": "init", "role": role})
				sock.sendto(response.encode("utf-8"), addr)

		elif msg_type == "move":
			move_data = message.get("move")
			sender_role = players.get(addr, "unknown")
			print(f"[MOVE] {addr} ({sender_role}): {move_data}")

			ack = json.dumps({
				"type": "ack",
				"seq": message.get("seq", 0)
			})
			sock.sendto(ack.encode("utf-8"), addr)

			broadcasting_msg = json.dumps({
				"type": "opponent_move",
				"move": move_data,
				"turn": "black" if sender_role == "white" else "white"
			}).encode("utf-8")

			for player_addr in players:
				if player_addr != addr:
					sock.sendto(broadcasting_msg, player_addr)

	except Exception as e:
		print(f"[ERROR] {e}")
