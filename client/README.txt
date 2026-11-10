체스 클라이언트 (UDP)
=====================

[윈도우에서 가장 쉬운 방법]
  1) ZIP 을 풀어서 chess-client 폴더를 연다.
  2) start.bat 을 더블클릭한다.   (Python 3.8 이상이 필요함. 없으면 python.org 에서 설치할 때
     첫 화면의 "Add python.exe to PATH" 를 체크한다.)
  Python 없이 쓰고 싶으면 아래 "exe 로 만들기" 를 참고.

서버 주소는 server.txt 에 적혀 있다 (IP주소 또는 IP주소:포트, 한 줄).
  - 서버의 공인 IP 가 바뀌면 server.txt 만 고치면 된다.
  - 서버와 같은 공유기 안에서 실행한다면 192.168.0.111:7878 을 적는다.

명령줄로 실행
  python3 client.py                  server.txt 의 서버에 접속
  python3 client.py 192.168.0.111    주소를 직접 지정 (server.txt 보다 우선)
  python3 client.py 서버주소 7878    주소와 포트를 지정
  python3 client.py --cli            창 없이 터미널 모드

  윈도우에서는 python3 대신 py 또는 python 을 쓰세요.

exe 로 만들기 (윈도우에서 한 번만, Python 이 설치된 PC 에서)
  build_exe.bat 을 더블클릭하면 PyInstaller 를 설치하고 dist 폴더에
  chess-client.exe 와 server.txt 를 만든다. 친구에게는 이 두 파일을 같은 폴더에 넣어 준다.
  (exe 는 server.txt 를 exe 와 같은 폴더에서 찾는다. 백신이 낯선 exe 를 경고하면 허용해야 할 수 있다.)

조작
  창 모드  : 기물을 클릭 -> 갈 수 있는 칸에 점이 표시됨 -> 도착 칸 클릭 (폰 승급은 자동으로 퀸)
  터미널   : e2e4 처럼 입력, 승급은 e7e8n 처럼 기물 글자를 붙임
             moves = 둘 수 있는 수 목록, quit = 종료

참고
  - 먼저 접속한 사람이 백, 두 번째가 흑, 그 뒤는 관전자입니다.
  - 서버는 접속자를 잊지 않으므로, 한 번 접속했다가 끊고 다시 접속하면 관전자가 될 수 있습니다.
    (서버를 재시작하면 자리가 초기화됩니다.)
  - 서버 주소가 안 맞거나 방화벽/포트포워딩이 없으면 "서버가 응답하지 않습니다"가 나옵니다.
  - chess_rules.py 는 체스 규칙(캐슬링, 앙파상, 승급, 체크메이트 판정), client.py 는 통신과 화면입니다.
