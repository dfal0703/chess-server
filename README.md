# chess-server

방 코드로 친구와 두는 **2인 온라인 체스**입니다. 서버와 클라이언트, UDP 위의 통신 프로토콜을 직접 만들었습니다.

| 구분 | 개인 프로젝트 |
|---|---|
| 기간 | 2026.10 ~ 2026.12 |
| 상태 | 플레이 가능 (공개 서버는 운영하지 않음) |

## 실행 화면

<p>
  <img src="docs/screenshots/title.png" width="240" alt="타이틀 화면">
  <img src="docs/screenshots/room.png" width="214" alt="방을 만들면 나오는 방 코드">
</p>

| 수 두기 (갈 수 있는 칸 표시) | 대국 종료 |
|---|---|
| ![대국 화면](docs/screenshots/board.png) | ![대국 종료 화면](docs/screenshots/result.png) |

## 기술 스택

Python (표준 라이브러리만) · UDP 소켓 · JSON 프로토콜 · tkinter · unittest · PyInstaller

## 주요 구현

- **UDP 위의 신뢰성**: 재전송, 순번, 하트비트, 재접속으로 패킷 손실과 연결 끊김에 대응
- **방 관리**: 공개·비공개 방, 방 코드 입장, 끊기거나 방치된 방 자동 정리
- **게임**: 캐슬링·앙파상·승급·체크메이트 판정, 창 모드와 터미널 모드
- **남용 방지**: 방 안에서 token 으로 본인 확인, 주소별 요청 수와 방 개수 제한
- **테스트**: 클라이언트 상태 머신, 실제 UDP 통합 테스트(손실·끊김·기권), 서버 방 로직 무작위 시나리오

## 진행 상황

방 만들기부터 대국 종료까지 동작합니다. 친구끼리 두는 용도라 통신 암호화와 계정이 없고, 수가 규칙에 맞는지는 클라이언트가 판정합니다.

## 실행

```
python server/chess_server.py   # 서버
python client/client.py         # 클라이언트
```

[클라이언트 ZIP](https://github.com/dfal0703/chess-server/raw/main/release/chess-client.zip) · [사용법](client/README.txt)

<sub>아직 별도의 라이선스를 부여하지 않았습니다.</sub>
