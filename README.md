# chess-server

UDP 기반 2인 온라인 체스. 방을 만들거나 방 목록/코드로 입장하면 서버가 백/흑을 무작위로 정합니다.
서버와 클라이언트 모두 **Python 표준 라이브러리만** 씁니다.

- 창(tkinter) 모드와 터미널 모드
- 캐슬링, 앙파상, 승급, 체크메이트 판정
- 공개 방 / 코드로만 들어오는 비공개 방
- 패킷 손실과 연결 끊김을 견디는 재전송, 하트비트, 재접속

> 공개 서버는 운영하지 않습니다. 서버를 직접 띄워서 플레이하세요.

## 화면

<p>
  <img src="docs/screenshots/title.png" width="240" alt="타이틀 화면">
  <img src="docs/screenshots/room.png" width="214" alt="방을 만들면 나오는 방 코드">
</p>

| 수 두기 (갈 수 있는 칸 표시) | 대국 종료 |
|---|---|
| ![대국 화면](docs/screenshots/board.png) | ![대국 종료 화면](docs/screenshots/result.png) |

## 빠른 시작

Python 3.8 이상이 필요합니다(테스트는 3.12에서 확인). 윈도우에서는 `python3` 대신 `py` 를 쓰세요.

```
git clone https://github.com/dfal0703/chess-server.git
cd chess-server

python3 server/chess_server.py          # 서버 (UDP). 다른 포트: python3 server/chess_server.py 포트번호
python3 client/client.py                # 클라이언트. client/server.txt 의 주소(기본 127.0.0.1)에 접속
python3 client/client.py 서버주소 포트  # 주소를 직접 지정
python3 client/client.py --cli          # 터미널 모드
```

같은 PC에서 클라이언트를 두 개 실행하면 혼자서도 확인할 수 있습니다.
인터넷을 통해 플레이하려면 서버 쪽 공유기와 방화벽에서 서버가 쓰는 UDP 포트(서버를 켜면 화면에 표시됩니다)를 열어야 합니다.

## 클라이언트만 받기 (윈도우)

[chess-client.zip](https://github.com/dfal0703/chess-server/raw/main/release/chess-client.zip)을 받아 풀고, `client/server.txt` 에 해당하는 `server.txt` 에 서버 주소를 적은 뒤 `start.bat` 을 더블클릭합니다.
자세한 사용법과 exe 만드는 법은 [client/README.txt](./client/README.txt).

## 구성

| 경로 | 내용 |
|---|---|
| `server/chess_server.py` | 서버: 방 관리, 프로토콜 v2 (전체 규칙은 파일 머리말) |
| `client/` | 클라이언트: 통신(`net.py`), 상태(`game.py`), 화면(`gui.py`, `cli.py`), 체스 규칙(`chess_rules.py`) |
| `tests/` | 클라이언트 상태 머신과 실제 UDP 통합 테스트 |
| `release/chess-client.zip` | 클라이언트 전용 배포 ZIP |
| `make_release.py` | 위 ZIP 생성 (내용이 같으면 같은 ZIP). `client/` 를 고치면 다시 실행해 함께 커밋 |

## 프로토콜 요약 (JSON, 패킷 하나에 메시지 하나)

방에 들어갈 때 클라이언트가 임의의 `token`을 만들어 `create`/`join_room`에 실어 보냅니다.
이후 방 안의 모든 메시지는 이 token으로 본인을 증명합니다(주소가 바뀌어도 같은 사람으로 취급).

| 클라이언트 → 서버 | 설명 |
|---|---|
| `list` | 열린 방 목록 |
| `create` / `join_room` | 방 만들기(공개/비공개) / 코드로 입장 |
| `ping` (2초마다) | 하트비트. 서버는 방 전체 상태(`status`)로 답하고, 뒤처졌으면 `sync`도 보냄 |
| `move` (+`seq`) | 수. 재전송되어도 서버가 한 번만 반영하고 `ack` |
| `finished` / `leave` | 규칙으로 대국이 끝났음을 알림(진 쪽의 보고는 바로, 그 밖에는 두 사람의 보고가 같아야 확정) / 방 나가기(대국 중이면 기권패) |

UDP는 패킷이 사라질 수 있어서, 요청은 응답이 올 때까지 재전송하고 서버 상태 알림은 하트비트 응답으로 복구합니다.

## 방 폐기 규칙

- **대기 중**: 방장이 나가면 즉시, 5분 이상 조용하면 폐기. 15초 이상 조용하면 목록에서 숨기고 입장을 거절.
- **대국 중**: 한쪽이 나가면 상대 승리. 10초 조용하면 상대에게 '연결 끊김'을 알리고, 60초 안에 못 돌아오면 상대 승리.
- **끝난 방**: 양쪽이 나가거나 사라지면 폐기, 끝난 지 5분이 지나면 폐기.
- 어떤 방이든 만든 지 6시간이 지나면 폐기.

## 테스트

```
cd server && python3 -m unittest && cd ..   # 서버 방 로직 (시간을 건너뛰며 폐기 규칙 검증, 무작위 시나리오 포함)
python3 -m unittest discover -s tests       # 클라이언트 상태 머신 + UDP 통합 테스트 (패킷 손실, 끊김, 기권 등)
```

## 한계

친구끼리 두는 용도로 만들었습니다.

- 통신은 **암호화하지 않습니다.**
- 계정이 없고, 방 안에서의 본인 확인은 임의의 token 으로만 합니다.
- 서버는 메시지 형식과 차례를 확인할 뿐 **수가 체스 규칙에 맞는지는 검증하지 않습니다.** 규칙 판정은 클라이언트가 합니다.
- UDP 는 발신 주소를 속일 수 있어서 서버는 IP 하나에서 처리하는 패킷 수와 방/수의 개수를 제한합니다. 여러 주소를 동원한 폭주는 막지 못합니다.

## 라이선스

아직 별도의 라이선스를 부여하지 않았습니다.
