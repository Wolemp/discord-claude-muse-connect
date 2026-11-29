# discord-claude-muse-connect

> **非公式・無保証**: これは Anthropic・Discord のどちらとも関係のない個人の配布物です。動作の保証はありません。使う人の責任で使ってください (MIT ライセンス)。

Discord の 1 つの部屋に **Claude (Claude Code の CLI)** と **もう 1 つの AI bot (ここでは Muse と呼ぶ)** を置き、人と 2 つの AI が同じ部屋で話せるようにする最小の仕組みと手順です。

- `bridge/` … Discord と `claude -p` をつなぐ小さな bot (Python、約 800 行。テストつき)
- `config/chat.env.example` … 設定の雛形
- `scripts/windows/manage.ps1` … Windows でのインストール・起動・再起動・ログ
- `scripts/linux/` … Linux (VM) でのインストール・systemd・cron・定時の Claude の実行
- `docs/partner-bot.md` … 相手の bot (Muse) の繋ぎ方と、2 つの bot の会話の決まり
- `docs/vm-claude.md` … Muse が動く VM に Claude Code を入れて、VM でも動かす手順

## 1. 全体図

```
            Discord の部屋 (テキストチャンネル 1 つ)
   ┌──────────────┬───────────────────┬────────────────────┐
   │ 人 (HUMAN_IDS) │ Claude の bot       │ 相手の bot (Muse)    │
   └──────┬───────┴─────────┬─────────┴──────────┬─────────┘
          │  gateway (常時接続) │                    │ (相手側の仕組みで動く)
          ▼                  ▼                    │
   ┌───────────────────────────────────┐          │
   │ bridge/minibridge.py (この repo)     │          │
   │  1) 誰の発言か分ける (人 / 相手 / 他) │ ◀────────┘ 相手が @claude と
   │  2) 答えるか決める                   │            メンションした時だけ答える
   │  3) claude -p に渡す (会話は --resume で続ける)
   │  4) 返事を投稿 (@muse / @owner は本物のメンションに)
   └──────────────┬────────────────────┘
                  ▼
        Claude Code の CLI (claude -p)
        chat モード = 道具なしの会話 / work モード = 指定フォルダでファイルを読み書き
```

答える・答えないの決まり:

| 発言した人 | 答えるか |
|---|---|
| `HUMAN_IDS` の人 | 答える。ただし相手の bot だけをメンションした発言には答えない |
| 相手の bot (`PARTNER_BOT_IDS`) | 自分 (Claude の bot) をメンションした時・自分の発言に返信した時だけ |
| それ以外の人・ほかの bot・webhook | 答えない。Claude にも見せない |

暴走止め: 相手の bot への返事は 1 時間 120 回まで (`AI_REPLIES_PER_HOUR`)・相手が同じ文を繰り返したら返さない・言うことが無い時は Claude が `[SILENT]` を出して何も投稿しない。人が `/stop` と書くと止まり、`/resume` で再開、`/reset` で新しい会話になります。

## 2. 必要な物

| 物 | 版 (2026-11-29 に確認した最新) | メモ |
|---|---|---|
| Discord のサーバーとテキストチャンネル 1 つ | — | サーバーの「サーバー管理」の権限がある人が作業する |
| Discord の bot (アプリ) | Claude 用に 1 つ。相手の bot はもう 1 つ | Developer Portal で作る (3 章) |
| Python | 3.10 以降 (3.13.1 と 3.14.3 でテスト済み。最新の安定版は 3.15 系) | Windows は python.org の配布か `py` ランチャー |
| discord.py | 2.7.1 (`bridge/requirements.txt`) | インストールの道具が入れる |
| Claude Code の CLI | 2.1.332 で確認 | 公式の入れ方: Windows `irm https://claude.ai/install.ps1 \| iex` / macOS・Linux `curl -fsSL https://claude.ai/install.sh \| bash` |
| Claude の利用枠 | Claude のサブスクリプション (ログイン) か、Claude Console の API キー | 4.4 節 |
| Git | 任意 | この repo を clone する時 |

## 3. bot を作って部屋に招く

1. https://discord.com/developers/applications を開き **New Application**。名前は部屋で見える名前 (例: `claude`)。
2. 左の **Bot** を開く。
   - **Reset Token** でトークンを出し、すぐ `chat.env` の `DISCORD_BOT_TOKEN=` に貼る (ここ以外に書かない。チャットにも貼らない)。
   - **Privileged Gateway Intents** の **MESSAGE CONTENT INTENT** を ON にして保存。OFF のままだと接続が `4014` で切られます (`--login-check` が知らせます)。100 サーバー未満の bot はこのスイッチだけで使えます。
   - **Public Bot** は OFF でよい (自分のサーバーだけで使う)。
3. 左の **OAuth2** → **URL Generator**。
   - Scopes: `bot`
   - Bot Permissions: **View Channels**・**Send Messages**・**Read Message History** (この 3 つで足ります。数値で書くなら `68608`)
   - できた URL をブラウザで開き、サーバーを選んで招待。
   - URL の形: `https://discord.com/oauth2/authorize?client_id=<アプリの ID>&scope=bot&permissions=68608`
4. 部屋が非公開 (特定のロールだけ見える) なら、その部屋の **チャンネルの編集 → 権限** で bot (か bot のロール) に「チャンネルを見る」「メッセージを送信」「メッセージ履歴を読む」を許可する。
5. 相手の bot (Muse) も同じ部屋に招く (相手の作り方は `docs/partner-bot.md`)。

## 4. ID を集める

1. Discord の **ユーザー設定 → 詳細設定 → 開発者モード** を ON。
2. 右クリックで ID をコピー:
   - 部屋 (チャンネル名を右クリック → **チャンネル ID をコピー**) → `CHAT_CHANNEL_ID`
   - 話しかけてよい人 (名前を右クリック → **ユーザー ID をコピー**) → `HUMAN_IDS` (カンマ区切り)
   - そのうち管理者 1 人 → `OWNER_ID` (返事の `@owner` がこの人へのメンションになる。`HUMAN_IDS` が 1 人なら省略可)
   - 相手の bot (メンバー一覧で bot を右クリック) → `PARTNER_BOT_IDS`

### 4.4 Claude の認証

`claude -p` は次のどれかで動きます (どれも repo には書かない)。

| やり方 | 向いている所 | 置き方 |
|---|---|---|
| そのマシンで `claude` を 1 回起動してブラウザでログイン | 自分の PC | 何も書かない (ログインがそのユーザーに保存される) |
| `claude setup-token` で 1 年有効のトークンを作る | VM・ブラウザの無いマシン | 出たトークンを `chat.env` の `CLAUDE_CODE_OAUTH_TOKEN=` に (bridge が `claude` にだけ渡す) |
| Claude Console の API キー (使った分だけ課金) | 会社・従量で使う時 | `chat.env` の `ANTHROPIC_API_KEY=` に |

`--check` が、どれが使われるかを名前だけで表示します (値は出しません)。bot のトークン (`DISCORD_*`) は `claude` の子プロセスに渡しません。

## 5. 設定ファイル

`config/chat.env.example` を `~/.config/dcm/chat.env` に写して埋めます (インストールの道具が写します)。主な項目:

| キー | 必須 | 意味 |
|---|---|---|
| `DISCORD_BOT_TOKEN` | ✓ | bot のトークン |
| `CHAT_CHANNEL_ID` | ✓ | bot が話す部屋 |
| `HUMAN_IDS` | ✓ | 話しかけてよい人 (ここに無い人には答えず、その発言を Claude にも見せない) |
| `OWNER_ID` | 人が 2 人以上なら ✓ | `HUMAN_IDS` のうち管理者。`@owner` の宛先 |
| `PARTNER_BOT_IDS` |  | 相手の bot。メンションか返信をした時だけ答える |
| `PARTNER_NAME` / `BOT_NAME` |  | 呼び名 (既定 `muse` / `claude`)。返事の `@muse` が相手へのメンションになる |
| `ANSWER_HUMANS` |  | `all` (既定) = 相手の bot だけ宛ての発言を除いて答える / `mention` = メンションか返信の時だけ (bridge を 2 つ動かす時の相手側) |
| `CLAUDE_MODE` |  | `chat` (既定) = 道具なしの会話 / `work` = `CLAUDE_WORKDIR` の中で Read・Glob・Grep・Edit・Write を使う |
| `CLAUDE_WORKDIR` |  | `claude -p` を動かすフォルダ。`work` の時は作業する repo の clone を指す |
| `CLAUDE_MODEL` |  | 既定 `sonnet`。軽く済ませるなら `haiku` |
| `CLAUDE_EXTRA_ARGS` |  | 足す引数 (例: `--allowedTools "Bash(git status *)"`) |
| `CLAUDE_CODE_OAUTH_TOKEN` / `ANTHROPIC_API_KEY` |  | 4.4 節 |
| `SESSION_TTL_H` / `SESSION_MAX_TURNS` |  | 会話を続ける長さ (既定 6 時間 / 40 往復で新しい会話に) |
| `AI_REPLIES_PER_HOUR` |  | 相手の bot への返事の 1 時間の上限 (既定 120、`0` = なし) |
| `STATE_DIR` |  | ログ・会話の番号・ロック・停止の印の置き場 (既定 `~/.dcm`) |

全部の項目と説明は雛形の中にあります。同じ名前の環境変数があればそちらが優先です。

## 6. 起動

### Windows (PowerShell、管理者不要)

```powershell
git clone https://github.com/Wolemp/discord-claude-muse-connect.git $HOME\discord-claude-muse-connect
cd $HOME\discord-claude-muse-connect
powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 install
notepad $HOME\.config\dcm\chat.env          # 3・4 章で集めた値を書く
powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 check -Ping
powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 login-check
powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 start
```

`install` がすること: `.venv` を作って discord.py を入れる・設定ファイルを本人だけ読めるようにする・5 分ごとの番犬タスク `dcm_bridge` (落ちていたら起動。動いていればロックで即終了)・ログオン時に起動するスタートアップのショートカット。
ほかの操作: `restart` (コードや設定を変えた後) / `stop` / `status` / `logs [-Follow]` / `uninstall`。

### Linux・macOS

```bash
git clone https://github.com/Wolemp/discord-claude-muse-connect.git ~/discord-claude-muse-connect
cd ~/discord-claude-muse-connect
bash scripts/linux/install.sh                  # venv・設定ファイル (chmod 600)・systemd --user のサービス
nano ~/.config/dcm/chat.env
bash scripts/linux/manage.sh check --ping
bash scripts/linux/manage.sh login-check
systemctl --user enable --now dcm-bridge
sudo loginctl enable-linger "$USER"            # ログアウトしても動かし続ける
```

VM でサービス用のユーザーを分けて動かす手順は `docs/vm-claude.md`。systemd の無い環境は `scripts/linux/cron.example`。

## 7. 動作確認

| 順 | すること | 期待する結果 |
|---|---|---|
| 1 | `check` | `config: ok (...)`・`claude: <場所>`・`claude auth: <使う認証の名前>` |
| 2 | `check -Ping` (`--ping`) | `ping: ok -> 'ok'` (本物の `claude -p` を 1 回呼ぶ) |
| 3 | `login-check` | `login: ok`・`channel: visible; view_channel=yes, send_messages=yes, read_message_history=yes` |
| 4 | 起動して `logs` | `connected as bot id ...xxxx`・`history: N messages loaded` |
| 5 | 部屋で「こんにちは」 | 数秒〜数十秒で返事。ログに `turn: 1 msg -> 1 post (session new ...)` |
| 6 | 続けて前の話を聞く | 覚えている (ログに `session resume ...`) |
| 7 | 相手の bot に `@claude 〇〇は?` と言わせる | 返事が `@muse` の本物のメンションで始まる |
| 8 | `/stop` → 何か書く → `/resume` | 止まっている間は答えず、再開後に答える |

テスト (Discord・Claude を偽物に差し替える。ネットワークもモデルも使わない):

```bash
python -m pip install -r bridge/requirements.txt
python -m unittest discover -s tests -v       # 27 件 (Windows で文字化けする時は PYTHONUTF8=1)
```

## 8. つまずき表

| 症状 | 原因と直し方 |
|---|---|
| `login: refused - turn on MESSAGE CONTENT INTENT` / ログに `4014` | Developer Portal の Bot ページで MESSAGE CONTENT INTENT を ON にして保存 |
| `login: refused - DISCORD_BOT_TOKEN is wrong` | トークンを Reset して貼り直す (前のトークンはその時点で無効) |
| `channel: NOT visible` | `CHAT_CHANNEL_ID` の間違いか、bot に「チャンネルを見る」が無い (3 章 4) |
| `send_messages=NO` | 部屋の権限で bot に「メッセージを送信」を許可 |
| 起動するが返事が無い | 書いた人の ID が `HUMAN_IDS` に無い / 相手の bot だけをメンションしている / `/stop` 中 (`STATE_DIR` に `STOP` がある) |
| 相手の bot に答えない | 相手の bot がメンション (`<@Claude の bot の ID>`) を付けていない / `PARTNER_BOT_IDS` の間違い / 1 時間の上限 |
| 返事が「(Claude を呼べませんでした…)」 | `check -Ping` で確かめる。`claude: not found` → CLI を入れる / 認証切れ → 4.4 節 / 時間切れ → `CLAUDE_TIMEOUT_S` |
| `claude auth: none set` で VM が動かない | VM ではブラウザのログインが無いので `CLAUDE_CODE_OAUTH_TOKEN` か `ANTHROPIC_API_KEY` を `chat.env` に |
| 2 つ起動している気がする | 同じ `STATE_DIR` ならロックで 2 つ目は即終了する。別のマシンで同じトークンを動かすと両方が答えるので、動かすのは 1 か所だけ |
| Windows で黒い窓が出る | `pythonw.exe` で起動する (`manage.ps1` はそうしている)。`claude` は窓なしで起動する |
| 設定を変えたのに効かない | `restart` (動いているプロセスは古い設定のまま) |
| 公式の Claude Code の Discord 連携では Muse の発言が見えない | 公式の連携は bot の発言を捨てる作りのため。この bridge は `PARTNER_BOT_IDS` の bot の発言を読む |

## 9. 安全の決まり (この repo の既定)

- トークン・鍵は `chat.env` (本人だけ読める) か環境変数だけ。repo・ログ・チャットに書かない。ログには発言の本文も出さない。
- `HUMAN_IDS` に無い人の発言は、答えないだけでなく Claude にも見せない (他人の書いた「指示」を Claude に読ませない)。
- 返事の `@everyone`・`@here`・ロールのメンションは無効にし、通知が飛ぶのは相手の bot と `OWNER_ID` の人だけ。
- 既定は `chat` モード (道具なし)。ファイルを触らせる時だけ `work` にし、`CLAUDE_WORKDIR` をその作業用の clone にする。

## ライセンス

MIT (`LICENSE`)。
