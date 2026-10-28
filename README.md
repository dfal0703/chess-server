# chess-game

UDP 기반 2인 체스. 서버가 접속자에게 백/흑을 배정하고 수를 상대에게 전달한다.

- `server/chess_server.py` : UDP 7878 서버 (`HOST = "0.0.0.0"`)
- `client/` : 클라이언트 (Python 3만 필요, 창 또는 터미널 모드). 사용법은 `client/README.txt`

프로토콜은 JSON: `join` -> `init`(역할), `move`(+`seq`) -> `ack`, 상대에게는 `opponent_move`.
