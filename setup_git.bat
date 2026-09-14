@echo off
chcp 65001 >nul
setlocal

rem 사용법: setup_git.bat https://github.com/본인계정/review-credibility-agent.git

set "REMOTE=%~1"
if "%REMOTE%"=="" (
  echo.
  echo   사용법: setup_git.bat ^<깃허브 저장소 URL^>
  echo   예시:   setup_git.bat https://github.com/Parksungje/review-credibility-agent.git
  echo.
  pause
  exit /b 1
)

git --version >nul 2>&1
if errorlevel 1 (
  echo.
  echo   git이 설치되어 있지 않습니다.
  echo   https://git-scm.com/download/win 에서 설치한 뒤 cmd를 새로 열고 다시 실행하세요.
  echo.
  pause
  exit /b 1
)

if exist .env (
  findstr /b /e /c:".env" .gitignore >nul
  if errorlevel 1 (
    echo.
    echo   !! .gitignore에 .env가 없습니다. API 키가 올라갈 수 있어 중단합니다.
    echo.
    pause
    exit /b 1
  )
  echo   [확인] .env는 커밋되지 않습니다.
)

echo.
echo 커밋을 쌓는 중...

git init -q
git branch -M main

git add requirements.txt .gitignore .env.example app\__init__.py app\config.py 2>nul
git commit -q -m "init: FastAPI 서버 골격과 설정 로더" 2>nul

git add app\registry.py 2>nul
git commit -q -m "feat: 도구 레지스트리와 AnalysisContext" 2>nul

git add app\tools\classify.py 2>nul
git commit -q -m "feat: 리뷰 분류 도구 (리뷰 분리, 별점 추출, 속성 태깅)" 2>nul

git add app\tools\sentiment.py 2>nul
git commit -q -m "feat: 감성 점수화 도구 (LLM 채점 + 한국어 사전 폴백)" 2>nul

git add app\tools\credibility.py 2>nul
git commit -q -m "feat: 별점 괴리 탐지 도구 (과장 리뷰 6가지 신호)" 2>nul

git add app\tools\__init__.py app\agent.py 2>nul
git commit -q -m "feat: 도구 3종 등록 및 에이전트 tool use 루프" 2>nul

git add app\main.py 2>nul
git commit -q -m "feat: API 엔드포인트 (/api/analyze, /api/pipeline, /api/tools)" 2>nul

git add tests 2>nul
git commit -q -m "test: 도구 단위 테스트 19개" 2>nul

git add web 2>nul
git commit -q -m "feat: 웹 UI (별점 괴리 게이지, 의심 리뷰 목록)" 2>nul

git add README.md docs Dockerfile 2>nul
git commit -q -m "docs: README, 개발일지, 실행 화면 캡처" 2>nul

git add . 2>nul
git commit -q -m "chore: 나머지 파일" 2>nul

echo.
echo 커밋 목록:
git log --oneline

echo.
echo 푸시하는 중...
git remote remove origin >nul 2>&1
git remote add origin "%REMOTE%"
git push -u origin main

echo.
echo 끝났습니다. 저장소를 새로고침해서 확인하세요.
echo.
pause
