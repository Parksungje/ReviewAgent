#!/usr/bin/env bash
# 프로젝트 폴더 안에서 실행하세요.
#   bash setup_git.sh https://github.com/본인계정/review-credibility-agent.git
#
# 하는 일: git 저장소를 만들고, 만든 순서대로 커밋을 쪼개서 쌓은 뒤 푸시합니다.

set -e

REMOTE="$1"
if [ -z "$REMOTE" ]; then
  echo "사용법: bash setup_git.sh <깃허브 저장소 URL>"
  echo "예시:   bash setup_git.sh https://github.com/mygithub/review-credibility-agent.git"
  exit 1
fi

# .env가 실수로 올라가는 걸 막는다
if [ -f .env ]; then
  echo "[확인] .env 파일이 있습니다. .gitignore에 들어있는지 검사합니다."
  grep -q "^\.env$" .gitignore || { echo "!! .gitignore에 .env가 없습니다. 중단합니다."; exit 1; }
  echo "[확인] 통과. .env는 커밋되지 않습니다."
fi

git init -q 2>/dev/null || true
git branch -M main

commit () {
  # $1 = 커밋 메시지, 나머지 = 파일들
  local msg="$1"; shift
  git add "$@" 2>/dev/null || true
  if git diff --cached --quiet; then
    echo "  (건너뜀: 변경 없음) $msg"
  else
    git commit -q -m "$msg"
    echo "  ✓ $msg"
  fi
}

echo "커밋을 쌓는 중..."
commit "init: FastAPI 서버 골격과 설정 로더" \
  requirements.txt .gitignore .env.example app/__init__.py app/config.py

commit "feat: 도구 레지스트리와 AnalysisContext" \
  app/registry.py

commit "feat: 리뷰 분류 도구 (리뷰 분리, 별점 추출, 속성 태깅)" \
  app/tools/classify.py

commit "feat: 감성 점수화 도구 (LLM 채점 + 한국어 사전 폴백)" \
  app/tools/sentiment.py

commit "feat: 별점 괴리 탐지 도구 (과장 리뷰 6가지 신호)" \
  app/tools/credibility.py

commit "feat: 도구 3종 등록 및 에이전트 tool use 루프" \
  app/tools/__init__.py app/agent.py

commit "feat: API 엔드포인트 (/api/analyze, /api/pipeline, /api/tools)" \
  app/main.py

commit "test: 도구 단위 테스트 19개" \
  tests/

commit "feat: 웹 UI (별점 괴리 게이지, 의심 리뷰 목록)" \
  web/

commit "docs: README, 개발일지, 실행 화면 캡처" \
  README.md docs/ Dockerfile

commit "chore: 나머지 파일" .

echo
echo "커밋 목록:"
git log --oneline

echo
echo "푸시하는 중..."
git remote remove origin 2>/dev/null || true
git remote add origin "$REMOTE"
git push -u origin main

echo
echo "완료. 저장소 주소: ${REMOTE%.git}"
