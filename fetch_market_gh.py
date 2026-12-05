name: 手动获取A股数据

on:
  workflow_dispatch:
  schedule:
    # 北京时间每周一至周五 15:35（UTC 07:35）收盘后自动更新一次
    - cron: '35 7 * * 1-5'

permissions:
  contents: write

jobs:
  fetch-data:
    runs-on: ubuntu-latest
    timeout-minutes: 25

    steps:
      - name: 检出仓库代码
        uses: actions/checkout@v4

      - name: 设置 Python 环境
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: 运行抓取脚本生成 market_gh.json
        run: python fetch_market_gh.py

      - name: 提交并推送最新 market_gh.json
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add data/market_gh.json
          if git diff --cached --quiet; then
            echo "No changes to commit"
          else
            git commit -m "chore: update market_gh.json"
            git push
          fi
