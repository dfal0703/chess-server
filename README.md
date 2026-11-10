# chess-game

UDP 기반 2인 체스. 타이틀 화면에서 방을 만들거나 방 목록/코드로 입장하고, 서버가 백/흑을 무작위로 배정한다.

- `server/chess_server.py` : UDP 7878 서버 (방 관리, 프로토콜 v2). 프로토콜과 방 폐기 규칙은 이 파일 머리말에 있다.
- `client/` : 클라이언트 (Python 3만 필요, 창 또는 터미널 모드). 사용법은 `client/README.txt`
- `release/chess-client.zip` : **클라이언트 전용 배포 ZIP** (서버/테스트 제외). 받아서 풀고 `start.bat` 더블클릭
- `make_release.py` : 위 ZIP 생성 (같은 내용이면 같은 ZIP이 나옴)

## 클라이언트만 받기 (윈도우)

저장소 전체가 아니라 ZIP 하나만 받으면 된다. 비공개 저장소라서 GitHub에 로그인한 브라우저에서 연다.

- 저장소 화면에서 `release/chess-client.zip` 을 열고 **Download raw file** (또는 아래 주소)
  `https://github.com/dfal0703/chess-server/raw/main/release/chess-client.zip`
- 압축을 풀면 `chess-client` 폴더 -> `start.bat` 더블클릭. 서버 주소는 `server.txt` 에 있다.
- ZIP 안의 `BUILD.txt` 에서 빌드 식별자와 날짜를 확인할 수 있다.

`client/` 를 고친 뒤에는 `python3 make_release.py` 로 ZIP을 다시 만들어 함께 커밋한다.

## 프로토콜 요약 (JSON, 패킷 하나에 메시지 하나)

방에 들어갈 때 클라이언트가 임의의 `token`을 만들어 `create`/`join_room`에 실어 보낸다.
이후 방 안의 모든 메시지는 이 token으로 본인을 증명한다 (주소가 바뀌어도 같은 사람으로 취급).

| 클라이언트 → 서버 | 설명 |
|---|---|
| `list` | 열린 방 목록 |
| `create` / `join_room` | 방 만들기(공개/비공개) / 코드로 입장 |
| `ping` (2초마다) | 하트비트. 서버는 방 전체 상태(`status`)로 답하고, 뒤처졌으면 `sync`도 보냄 |
| `move` (+`seq`) | 수. 재전송되어도 서버가 한 번만 반영하고 `ack` |
| `finished` / `leave` | 규칙으로 대국이 끝났음을 알림 / 방 나가기(대국 중이면 기권패) |

UDP는 패킷이 사라질 수 있어서, 요청은 응답이 올 때까지 재전송하고 서버 상태 알림은 하트비트 응답으로 복구한다.

## 방 폐기 규칙

- 대기 중: 방장이 나가면 즉시, 방장이 5분 이상 조용하면 폐기. 15초 이상 조용하면 목록에서 숨기고 입장을 거절.
- 대국 중: 한쪽이 나가면 상대 승리. 10초 조용하면 상대에게 '연결 끊김'을 알리고, 60초 안에 못 돌아오면 상대 승리.
- 끝난 방: 양쪽이 나가거나 사라지면 폐기, 끝난 지 5분이 지나면 폐기. 어떤 방이든 6시간이 지나면 폐기.

## 테스트

```
cd server && python3 -m unittest          # 서버 방 로직 (시간을 건너뛰며 폐기 규칙 검증, 무작위 시나리오 포함)
python3 -m unittest discover -s tests     # 클라이언트 상태 머신 + 실제 UDP 통합 테스트 (패킷 손실, 끊김, 기권 등)
```
