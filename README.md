# 作品記録

映画・漫画・ドラマ・アニメ・本などの作品を記録するStreamlitアプリです。作品情報は手入力し、記録は同じフォルダーのSQLiteデータベース `works.db` に保存します。

## ローカルで起動

Pythonをインストールし、ワークスペースフォルダーで次を実行します。

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

ブラウザーで表示されたローカルURLを開いてください。`works.db` はアプリの初回起動時に自動作成されます。

## Renderにデプロイ

GitHubにこのフォルダーのファイルを登録し、Renderで **New → Web Service** を選んでGitHubリポジトリを接続します。設定は次のとおりです。

- Runtime: Python
- Build Command: `pip install -r requirements.txt`
- Start Command: `streamlit run app.py --server.port $PORT --server.address 0.0.0.0`

ログイン機能はありません。公開URLを知っている人は記録を閲覧・編集できます。Render無料プランでは再起動時にSQLiteのデータが消える場合があるため、バックアップタブから定期的にCSVを保存してください。
